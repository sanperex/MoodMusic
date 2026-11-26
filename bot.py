import asyncio
import logging
from html import escape

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)

from config import TELEGRAM_TOKEN, EMOCIONES_LABEL
from emotion_analyzer import analizar_emocion
from recommender import generar_recomendaciones
from music_client import estado_cuota_youtube

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("moodmusic")

HTML = ParseMode.HTML
LIMITE_CAPTION = 1024   # Telegram no acepta captions de foto más largos
LOTES_GUARDADOS = 5     # tandas recientes cuyos botones 👍/👎 siguen funcionando

# Estados de la conversación
(
    PEDIR_GENEROS,
    PEDIR_ARTISTAS,
    ESPERANDO_ANIMO,
    ELEGIR_ESTRATEGIA,
    INTERACCION_POST_REC,
) = range(5)

PALABRAS_NINGUNO = {"ninguno", "ninguna", "no", "nada", "-"}


def _e(texto) -> str:
    """Escapa texto externo (YouTube/Last.fm) para parse_mode=HTML."""
    return escape(str(texto), quote=False)


def _recortar(texto, maximo: int) -> str:
    texto = str(texto)
    return texto if len(texto) <= maximo else texto[: maximo - 1] + "…"


def _inicializar_sesion(user_data: dict):
    """Inicializa o reinicia los datos en memoria RAM de la sesión del usuario."""
    user_data["generos"] = []
    user_data["artistas"] = []
    user_data["emocion_actual"] = "neutralidad"
    user_data["estrategia_actual"] = "acompanar"
    user_data["canciones_gustadas"] = []
    user_data["canciones_rechazadas"] = []
    user_data["historial_ids"] = set()
    user_data["lotes"] = {}
    user_data["contador_lotes"] = 0
    user_data["procesando"] = False


def _asegurar_sesion(user_data: dict):
    if "historial_ids" not in user_data:
        _inicializar_sesion(user_data)


def _leer_lista(texto: str) -> list[str]:
    texto = (texto or "").strip()
    if texto.lower() in PALABRAS_NINGUNO:
        return []
    return [x.strip() for x in texto.split(",") if x.strip()][:5]


def _teclado_emociones_manuales() -> InlineKeyboardMarkup:
    """Botones para selección manual de estado de ánimo."""
    botones = [
        [
            InlineKeyboardButton("Alegría 😊", callback_data="emo_alegria"),
            InlineKeyboardButton("Tristeza 😢", callback_data="emo_tristeza"),
            InlineKeyboardButton("Enojo 😠", callback_data="emo_enojo"),
        ],
        [
            InlineKeyboardButton("Miedo 😨", callback_data="emo_miedo"),
            InlineKeyboardButton("Neutralidad 😐", callback_data="emo_neutralidad"),
            InlineKeyboardButton("Sorpresa 😲", callback_data="emo_sorpresa"),
        ],
        [
            InlineKeyboardButton("Tranquilidad 😌", callback_data="emo_tranquilidad"),
            InlineKeyboardButton("Estrés 😫", callback_data="emo_estres"),
            InlineKeyboardButton("Cansancio 😴", callback_data="emo_cansancio"),
        ],
    ]
    return InlineKeyboardMarkup(botones)


def _teclado_estrategia() -> InlineKeyboardMarkup:
    """Botones para elegir acompañar o cambiar el ánimo."""
    botones = [
        [InlineKeyboardButton("🎧 Acompañar mi emoción", callback_data="est_acompanar")],
        [InlineKeyboardButton("✨ Cambiar mi ánimo", callback_data="est_cambiar")],
    ]
    return InlineKeyboardMarkup(botones)


def _teclado_tarjeta_cancion(lote: int, indice: int, url_youtube: str) -> InlineKeyboardMarkup:
    """Botones debajo de cada tarjeta. El callback lleva el número de tanda para que
    votar una tarjeta vieja no afecte a la canción equivocada."""
    botones = [
        [InlineKeyboardButton("▶️ Escuchar en YouTube", url=url_youtube)],
        [
            InlineKeyboardButton("👍 Me gusta", callback_data=f"like_{lote}_{indice}"),
            InlineKeyboardButton("👎 Rechazar", callback_data=f"dislike_{lote}_{indice}"),
        ],
    ]
    return InlineKeyboardMarkup(botones)


def _teclado_votado(url_youtube: str, texto: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("▶️ Escuchar en YouTube", url=url_youtube)],
        [InlineKeyboardButton(texto, callback_data="ya_votado")],
    ])


def _teclado_navegacion_final() -> InlineKeyboardMarkup:
    """Botones finales después de mostrar las 3 tarjetas."""
    botones = [
        [
            InlineKeyboardButton("🔄 Otras 3 canciones", callback_data="accion_mas"),
            InlineKeyboardButton("🎭 Cambiar ánimo", callback_data="accion_animo"),
        ],
        [InlineKeyboardButton("🎸 Actualizar mis gustos", callback_data="accion_gustos")],
    ]
    return InlineKeyboardMarkup(botones)


def _caption_tarjeta(r: dict) -> str:
    """Tarjeta con los 6 elementos obligatorios, en HTML seguro y dentro de 1024 caracteres."""
    enlace = r["enlace"]
    texto_enlace = enlace.replace("https://", "").replace("www.", "")
    caption = (
        f"🎵 <b>Canción:</b> {_e(_recortar(r['cancion'], 90))}\n"
        f"🎤 <b>Artista:</b> {_e(_recortar(r['artista'], 70))}\n"
        f"🎸 <b>Género musical:</b> {_e(_recortar(r['genero'], 50))}\n"
        f"🌤️ <b>Ambiente:</b> {_e(_recortar(r['ambiente'], 200))}\n"
        f"💡 <b>Motivo:</b> {_e(_recortar(r['motivo'], 350))}\n"
        f"🔗 <b>Enlace:</b> <a href=\"{escape(enlace, quote=True)}\">{_e(_recortar(texto_enlace, 60))}</a>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 <b>Afinidad ML:</b> {r['_afinidad']}%"
    )
    # Los recortes por campo garantizan < LIMITE_CAPTION de texto visible.
    # No se corta el string completo para no partir una etiqueta HTML.
    return caption


# ─── Configuración de menú nativo de Telegram ─────────────────────────────────

async def configurar_menu_comandos(application: Application):
    """Registra los comandos rápidos en el botón de Menú de Telegram."""
    comandos = [
        BotCommand("start", "Iniciar MoodMusic desde cero"),
        BotCommand("animo", "Evaluar un nuevo estado de ánimo"),
        BotCommand("gustos", "Actualizar géneros y artistas favoritos"),
        BotCommand("cancelar", "Pausar la sesión actual"),
    ]
    await application.bot.set_my_commands(comandos)
    logger.info("Cuota YouTube al iniciar: %s", estado_cuota_youtube())


# ─── Handlers del flujo conversacional ────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Punto de entrada (/start)."""
    _inicializar_sesion(context.user_data)

    mensaje_bienvenida = (
        "🎧 <b>¡Bienvenido a MoodMusic!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "Soy tu asistente musical con Inteligencia Artificial. Analizo tus emociones "
        "y tus gustos para recomendarte canciones a medida.\n\n"
        "📌 <b>Paso 1 de 3 — Géneros favoritos</b>\n"
        "Escríbeme los géneros que más disfrutas separados por comas "
        "(ejemplo: <i>rock, pop, vallenato, salsa</i>).\n"
        "<i>(Si no tienes preferencia, escribe: ninguno)</i>"
    )
    await update.message.reply_text(mensaje_bienvenida, parse_mode=HTML)
    return PEDIR_GENEROS


async def comando_gustos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Permite actualizar géneros y artistas sin borrar el historial de likes."""
    _asegurar_sesion(context.user_data)
    await update.message.reply_text(
        "🎸 <b>Actualización de preferencias</b>\n\n"
        "Escríbeme tus nuevos <b>géneros musicales favoritos</b> separados por comas "
        "(o escribe <i>ninguno</i>):",
        parse_mode=HTML,
    )
    return PEDIR_GENEROS


async def comando_animo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Permite ir directo a evaluar el estado de ánimo actual."""
    _asegurar_sesion(context.user_data)
    await update.message.reply_text(
        "🎭 <b>¿Cómo te sientes en este momento?</b>\n\n"
        "Escríbeme libremente cómo va tu día o selecciona una emoción abajo 👇",
        parse_mode=HTML,
        reply_markup=_teclado_emociones_manuales(),
    )
    return ESPERANDO_ANIMO


async def recibir_generos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Guarda géneros y solicita artistas."""
    _asegurar_sesion(context.user_data)
    context.user_data["generos"] = _leer_lista(update.message.text)

    mensaje = (
        "✅ ¡Géneros registrados!\n\n"
        "🎤 <b>Paso 2 de 3 — Artistas favoritos</b>\n"
        "Ahora escríbeme tus <b>artistas o bandas favoritas</b> separados por comas "
        "(ejemplo: <i>Coldplay, Soda Stereo, Shakira</i>).\n"
        "<i>(Si prefieres no especificar, escribe: ninguno)</i>"
    )
    await update.message.reply_text(mensaje, parse_mode=HTML)
    return PEDIR_ARTISTAS


async def recibir_artistas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Guarda artistas y solicita el estado emocional."""
    _asegurar_sesion(context.user_data)
    context.user_data["artistas"] = _leer_lista(update.message.text)

    mensaje = (
        "🎶 ¡Perfil musical configurado!\n\n"
        "🧠 <b>Paso 3 de 3 — ¿Cómo te sientes hoy?</b>\n"
        "• <b>Reconocimiento automático:</b> Escríbeme un mensaje contando cómo te sientes.\n"
        "• <b>Reconocimiento manual:</b> Elige una emoción en los botones 👇"
    )
    await update.message.reply_text(mensaje, parse_mode=HTML, reply_markup=_teclado_emociones_manuales())
    return ESPERANDO_ANIMO


async def procesar_animo_texto(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Analiza el texto libre del usuario con pysentimiento (en un hilo aparte)."""
    _asegurar_sesion(context.user_data)
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

    try:
        # El modelo es pesado: correrlo en un hilo evita congelar el bot para otros usuarios
        analisis = await asyncio.to_thread(analizar_emocion, update.message.text or "")
    except Exception:
        logger.exception("Fallo el análisis de emoción")
        await update.message.reply_text(
            "⚠️ No pude analizar tu mensaje. Elige tu emoción con los botones 👇",
            reply_markup=_teclado_emociones_manuales(),
        )
        return ESPERANDO_ANIMO

    context.user_data["emocion_actual"] = analisis["emocion_clave"]
    mensaje = (
        f"🔍 <b>Emoción detectada:</b> {_e(analisis['emocion_label'])}\n"
        f"📊 <b>Confianza del modelo NLP:</b> {_e(analisis['confianza'])}%\n\n"
        "¿Qué experiencia musical buscas ahora?"
    )
    await update.message.reply_text(mensaje, parse_mode=HTML, reply_markup=_teclado_estrategia())
    return ELEGIR_ESTRATEGIA


async def procesar_animo_boton(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Registra la emoción seleccionada manualmente."""
    _asegurar_sesion(context.user_data)
    query = update.callback_query
    await query.answer()

    emocion_clave = query.data.replace("emo_", "")
    context.user_data["emocion_actual"] = emocion_clave
    emocion_label = EMOCIONES_LABEL.get(emocion_clave, emocion_clave.capitalize())

    mensaje = (
        f"🎭 <b>Emoción seleccionada:</b> {_e(emocion_label)}\n\n"
        "¿Qué experiencia musical buscas ahora?"
    )
    await query.edit_message_text(mensaje, parse_mode=HTML, reply_markup=_teclado_estrategia())
    return ELEGIR_ESTRATEGIA


async def _enviar_tarjeta(chat_id: int, context: ContextTypes.DEFAULT_TYPE, r: dict, teclado):
    """Envía una tarjeta con foto; si la portada falla, la envía como texto."""
    caption = _caption_tarjeta(r)
    try:
        await context.bot.send_photo(
            chat_id=chat_id, photo=r["portada"], caption=caption, parse_mode=HTML, reply_markup=teclado,
        )
        return
    except BadRequest as e:
        logger.warning("Portada rechazada por Telegram (%s). Envío sin foto.", e)
    except TelegramError as e:
        logger.warning("Error de red enviando foto (%s). Reintento como texto.", e)

    try:
        await context.bot.send_message(
            chat_id=chat_id, text=caption, parse_mode=HTML,
            disable_web_page_preview=True, reply_markup=teclado,
        )
    except BadRequest:
        # Último recurso: texto plano sin formato (nunca debería pasar con HTML escapado)
        logger.exception("Caption HTML inválido, envío texto plano")
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"🎵 {r['cancion']} — {r['artista']}\n🔗 {r['enlace']}",
            reply_markup=teclado,
        )


async def _enviar_tarjetas_recomendacion(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    """Genera el Top 3 y envía cada canción como una tarjeta visual con su portada."""
    ud = context.user_data
    _asegurar_sesion(ud)
    await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.UPLOAD_PHOTO)

    emocion = ud.get("emocion_actual", "neutralidad")
    estrategia = ud.get("estrategia_actual", "acompanar")

    try:
        # requests + scikit-learn son bloqueantes: se corren fuera del loop asíncrono
        recs = await asyncio.to_thread(
            generar_recomendaciones,
            emocion_clave=emocion,
            estrategia=estrategia,
            generos_favoritos=list(ud.get("generos", [])),
            artistas_favoritos=list(ud.get("artistas", [])),
            canciones_gustadas=list(ud.get("canciones_gustadas", [])),
            historial_ids=set(ud.get("historial_ids", set())),
            canciones_rechazadas=list(ud.get("canciones_rechazadas", [])),
        )
    except Exception:
        logger.exception("Fallo generando recomendaciones")
        await context.bot.send_message(
            chat_id=chat_id,
            text="⚠️ Tuve un problema de conexión con los servicios de música. Intenta de nuevo en un momento.",
            reply_markup=_teclado_navegacion_final(),
        )
        return

    if not recs:
        await context.bot.send_message(
            chat_id=chat_id,
            text="⚠️ No encontré canciones nuevas con esos criterios. Prueba con /animo o /gustos.",
        )
        return

    # Guardar la tanda con su número; se conservan solo las últimas LOTES_GUARDADOS
    ud["contador_lotes"] = ud.get("contador_lotes", 0) + 1
    lote = ud["contador_lotes"]
    ud["lotes"][lote] = recs
    for viejo in sorted(ud["lotes"])[:-LOTES_GUARDADOS]:
        del ud["lotes"][viejo]
    for r in recs:
        ud["historial_ids"].add(r["_clave"])

    titulo_estrategia = "Acompañar tu emoción" if estrategia == "acompanar" else "Cambiar tu ánimo"
    emocion_label = EMOCIONES_LABEL.get(emocion, emocion)

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            "✨ <b>MoodMusic te recomienda</b>\n"
            f"Estado: <b>{_e(emocion_label)}</b> | Objetivo: <i>{_e(titulo_estrategia)}</i>"
        ),
        parse_mode=HTML,
    )

    for i, r in enumerate(recs):
        await _enviar_tarjeta(chat_id, context, r, _teclado_tarjeta_cancion(lote, i, r["enlace"]))

    await context.bot.send_message(
        chat_id=chat_id,
        text="👇 <b>Valora tus recomendaciones</b> con 👍 o 👎 para mejorar el modelo, o elige qué hacer ahora:",
        parse_mode=HTML,
        reply_markup=_teclado_navegacion_final(),
    )


async def _recomendar_con_bloqueo(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    """Evita que dos clics seguidos lancen dos búsquedas (y gasten cuota doble)."""
    context.user_data["procesando"] = True
    try:
        await _enviar_tarjetas_recomendacion(chat_id, context)
    finally:
        context.user_data["procesando"] = False


async def procesar_estrategia(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Recibe la estrategia elegida y dispara el envío de las 3 tarjetas."""
    _asegurar_sesion(context.user_data)
    query = update.callback_query
    if context.user_data.get("procesando"):
        await query.answer("⏳ Ya estoy buscando tus canciones...")
        return ELEGIR_ESTRATEGIA
    await query.answer()

    context.user_data["estrategia_actual"] = query.data.replace("est_", "")
    await query.edit_message_text("⏳ Calculando afinidad musical y buscando portadas en YouTube...")
    await _recomendar_con_bloqueo(update.effective_chat.id, context)
    return INTERACCION_POST_REC


def _buscar_cancion_votada(context: ContextTypes.DEFAULT_TYPE, data: str):
    """'like_3_1' -> canción 1 de la tanda 3 (o None si ya no existe)."""
    try:
        _, lote, idx = data.split("_")
        recs = context.user_data.get("lotes", {}).get(int(lote), [])
        idx = int(idx)
        return recs[idx] if 0 <= idx < len(recs) else None
    except (ValueError, IndexError):
        return None


async def manejar_feedback_y_acciones(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Gestiona los botones 👍 / 👎 de cada tarjeta y las acciones del panel final."""
    _asegurar_sesion(context.user_data)
    ud = context.user_data
    query = update.callback_query
    data = query.data or ""

    if data.startswith(("like_", "dislike_")):
        cancion = _buscar_cancion_votada(context, data)
        if cancion is None:
            await query.answer("Esta tarjeta es antigua; ya no puedo valorarla.", show_alert=False)
            return INTERACCION_POST_REC

        perfil = {"clave": cancion["_clave"], "texto_caracteristicas": cancion["_texto_caracteristicas"]}
        if data.startswith("like_"):
            ud["canciones_rechazadas"] = [x for x in ud["canciones_rechazadas"] if x["clave"] != perfil["clave"]]
            if all(x.get("clave") != perfil["clave"] for x in ud["canciones_gustadas"]):
                ud["canciones_gustadas"].append(perfil)
            await query.answer(_recortar(f"👍 ¡Genial! Aprenderé de '{cancion['cancion']}'", 190))
            nuevo = _teclado_votado(cancion["enlace"], "✅ Te gustó (Aprendido por el modelo)")
        else:
            ud["canciones_gustadas"] = [x for x in ud["canciones_gustadas"] if x.get("clave") != perfil["clave"]]
            if all(x["clave"] != perfil["clave"] for x in ud["canciones_rechazadas"]):
                ud["canciones_rechazadas"].append(perfil)
            await query.answer(_recortar(f"👎 Entendido, evitaré '{cancion['cancion']}'", 190))
            nuevo = _teclado_votado(cancion["enlace"], "❌ Descartada (No se repetirá)")

        try:
            await query.edit_message_reply_markup(reply_markup=nuevo)
        except BadRequest as e:  # p. ej. "message is not modified" o mensaje muy viejo
            logger.info("No se pudo actualizar el teclado: %s", e)
        return INTERACCION_POST_REC

    if data == "ya_votado":
        await query.answer("Ya valoraste esta canción 👍")
        return INTERACCION_POST_REC

    if data == "accion_mas":
        if ud.get("procesando"):
            await query.answer("⏳ Ya estoy buscando tus canciones...")
            return INTERACCION_POST_REC
        await query.answer()
        await query.edit_message_text("🔄 Recalculando modelo con tus valoraciones...")
        await _recomendar_con_bloqueo(update.effective_chat.id, context)
        return INTERACCION_POST_REC

    if data == "accion_animo":
        await query.answer()
        await query.edit_message_text(
            "🎭 <b>Cuéntame cómo te sientes ahora</b> o elige una emoción:",
            parse_mode=HTML,
            reply_markup=_teclado_emociones_manuales(),
        )
        return ESPERANDO_ANIMO

    if data == "accion_gustos":
        await query.answer()
        await query.edit_message_text(
            "🎸 Escríbeme tus nuevos <b>géneros musicales favoritos</b> separados por comas (o <i>ninguno</i>):",
            parse_mode=HTML,
        )
        return PEDIR_GENEROS

    await query.answer()
    return INTERACCION_POST_REC


async def voto_en_otro_estado(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Permite votar tarjetas aunque el usuario ya esté eligiendo otro ánimo.
    Devuelve None para NO cambiar el estado actual de la conversación."""
    await manejar_feedback_y_acciones(update, context)
    return None


async def cancelar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Detiene la conversación actual."""
    await update.message.reply_text("👋 Sesión pausada. Usa /start o /animo cuando quieras volver.")
    return ConversationHandler.END


async def boton_fuera_de_sesion(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Botones viejos tras /cancelar o tras reiniciar el bot (la RAM se borra)."""
    await update.callback_query.answer("La sesión terminó. Usa /start o /animo para seguir 🎧", show_alert=True)


async def manejar_errores(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Registra cualquier error no controlado sin tumbar el bot."""
    logger.error("Error no controlado", exc_info=context.error)


# ─── Ejecución principal ──────────────────────────────────────────────────────

def main():
    if not TELEGRAM_TOKEN:
        print("❌ ERROR: TELEGRAM_TOKEN no configurado en el archivo .env")
        return

    app = ApplicationBuilder().token(TELEGRAM_TOKEN).post_init(configurar_menu_comandos).build()

    texto_libre = filters.TEXT & ~filters.COMMAND
    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CommandHandler("animo", comando_animo),
            CommandHandler("gustos", comando_gustos),
        ],
        states={
            PEDIR_GENEROS: [MessageHandler(texto_libre, recibir_generos)],
            PEDIR_ARTISTAS: [MessageHandler(texto_libre, recibir_artistas)],
            ESPERANDO_ANIMO: [
                MessageHandler(texto_libre, procesar_animo_texto),
                CallbackQueryHandler(procesar_animo_boton, pattern="^emo_"),
            ],
            ELEGIR_ESTRATEGIA: [
                CallbackQueryHandler(procesar_estrategia, pattern="^est_"),
                MessageHandler(texto_libre, procesar_animo_texto),  # re-analiza si escribe otra vez
            ],
            INTERACCION_POST_REC: [
                CallbackQueryHandler(manejar_feedback_y_acciones),
                MessageHandler(texto_libre, procesar_animo_texto),  # escribir = nuevo ánimo
            ],
        },
        fallbacks=[
            CommandHandler("start", start),
            CommandHandler("animo", comando_animo),
            CommandHandler("gustos", comando_gustos),
            CommandHandler("cancelar", cancelar),
            CallbackQueryHandler(voto_en_otro_estado, pattern=r"^(like_|dislike_|ya_votado$)"),
        ],
    )

    app.add_handler(conv_handler)
    app.add_handler(CallbackQueryHandler(boton_fuera_de_sesion))
    app.add_error_handler(manejar_errores)

    print("🟢 MoodMusic (con YouTube + Portadas) corriendo en Telegram...")
    app.run_polling()


if __name__ == "__main__":
    main()
