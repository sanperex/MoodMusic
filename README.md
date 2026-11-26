# 🎧 MoodMusic

Bot de Telegram que recomienda música según **cómo te sientes** y **lo que te gusta escuchar**.

Le cuentas tu día con tus palabras (o eliges una emoción con un botón), decides si quieres **acompañar** tu emoción o **cambiar** tu ánimo, y el bot te entrega un **Top 3** de canciones con portada, enlace a YouTube y un puntaje de afinidad calculado con Machine Learning.

> Proyecto académico — Machine Learning, SENA.

---

## ✨ Qué hace

- **Detecta tu emoción en español** a partir de texto libre, con un modelo de NLP preentrenado (RoBERTuito vía `pysentimiento`).
- **Tiene en cuenta tus gustos**: géneros y artistas favoritos, incluidos géneros regionales como vallenato, carranga, salsa, música popular o reggaetón.
- **Dos estrategias**: 🎧 *Acompañar mi emoción* o ✨ *Cambiar mi ánimo*.
- **Aprende durante la conversación**: cada 👍 acerca las siguientes recomendaciones a esa canción y cada 👎 aleja las parecidas.
- **Tarjetas visuales** con los 6 elementos de cada recomendación:

| Elemento | Ejemplo |
|---|---|
| 🎵 Canción | Cásate Conmigo |
| 🎤 Artista | Silvestre Dangond |
| 🎸 Género musical | Vallenato |
| 🌤️ Ambiente | Alegre, vibrante y lleno de energía positiva |
| 💡 Motivo | Por qué encaja con tu emoción y tus gustos |
| 🔗 Enlace | youtube.com/watch?v=… |

Además muestra el **% de afinidad ML** y los botones ▶️ Escuchar, 👍 Me gusta y 👎 Rechazar.

---

## 🧠 Cómo funciona

```mermaid
flowchart LR
    A[Mensaje del usuario] --> B[pysentimiento<br/>emoción en español]
    B --> C[Emoción + estrategia<br/>→ etiquetas musicales]
    C --> D[Last.fm + YouTube<br/>canciones candidatas]
    D --> E[TF-IDF + similitud del coseno<br/>puntaje de afinidad]
    E --> F[Top 3 en tarjetas]
    F -- 👍 / 👎 --> E
```

1. **Emoción:** el modelo clasifica el texto (alegría, tristeza, enojo, miedo, sorpresa, neutralidad). También se pueden elegir tranquilidad, estrés o cansancio con los botones.
2. **Reglas musicales:** cada combinación *(emoción, estrategia)* se traduce en etiquetas de Last.fm, un ambiente y un motivo (`config.py`).
3. **Candidatas:** se buscan canciones de tus géneros y artistas en Last.fm. Si tu género tiene pocas canciones allí, o para darle el matiz emocional, se hace una búsqueda combinada en YouTube (ej. *"vallenato alegre"*).
4. **Recomendador por contenido:** cada canción se describe con un texto (artista, género, etiquetas) y se vectoriza con **TF-IDF**. La afinidad se calcula con **similitud del coseno** frente a tres perfiles del usuario:

   ```
   afinidad = 0.55 · gustos + 0.30 · emoción + 0.15 · likes − 0.30 · parecido a canciones rechazadas
   ```

   Si una parte está vacía (por ejemplo, no diste gustos), su peso se reparte entre las demás.
5. **Variedad:** máximo 2 canciones del mismo artista por tanda, y nunca se repite una canción rechazada.

---

## 🛠️ Tecnologías

| Uso | Herramienta |
|---|---|
| Bot | `python-telegram-bot` 20.7 (asíncrono, `ConversationHandler`) |
| NLP | `pysentimiento` + `transformers` + `torch` |
| Machine Learning | `scikit-learn` (`TfidfVectorizer`, `cosine_similarity`) |
| Catálogo musical | Last.fm API 2.0 |
| Enlaces y portadas | YouTube Data API v3 |
| Configuración | `python-dotenv` |

Probado con **Python 3.12** en Windows.

---

## 📁 Estructura

```
moodMusic/
├── bot.py               # Conversación de Telegram, tarjetas y botones 👍/👎
├── config.py            # Claves, emociones y mapeo emoción → música
├── emotion_analyzer.py  # Modelo de emociones en español
├── music_client.py      # Last.fm + YouTube, caché y control de cuota
├── recommender.py       # TF-IDF + coseno, perfil del usuario y Top 3
└── requirements.txt
```

---

## 🚀 Instalación

**1. Clona el repositorio**
```bash
git clone https://github.com/sanperex/MoodMusic.git
cd MoodMusic
```

**2. Crea y activa un entorno virtual**
```bash
python -m venv .venv
```
- Windows: `.venv\Scripts\activate`
- Linux / macOS: `source .venv/bin/activate`

**3. Instala las dependencias**
```bash
pip install -r requirements.txt
```
> La primera ejecución descarga el modelo de emociones (unos cientos de MB).

**4. Consigue las claves**

| Variable | Dónde se obtiene |
|---|---|
| `TELEGRAM_TOKEN` | Habla con [@BotFather](https://t.me/BotFather) en Telegram → `/newbot` |
| `LASTFM_API_KEY` | [last.fm/api/account/create](https://www.last.fm/api/account/create) |
| `YOUTUBE_API_KEY` | [Google Cloud Console](https://console.cloud.google.com/) → habilita *YouTube Data API v3* → Credenciales |

**5. Crea un archivo `.env`** en la raíz del proyecto:
```env
TELEGRAM_TOKEN=tu_token_de_telegram
LASTFM_API_KEY=tu_clave_de_lastfm
YOUTUBE_API_KEY=tu_clave_de_youtube

# Opcionales
YOUTUBE_MODO_AHORRO=0
YOUTUBE_LIMITE_UNIDADES=9000
```
> ⚠️ El `.env` está en `.gitignore`. Nunca lo subas al repositorio.

**6. Ejecuta el bot**
```bash
python bot.py
```
Cuando veas `🟢 MoodMusic ... corriendo en Telegram...`, abre tu bot en Telegram y escribe `/start`.

---

## 💬 Comandos

| Comando | Qué hace |
|---|---|
| `/start` | Empieza de cero: géneros → artistas → emoción |
| `/animo` | Evalúa un nuevo estado de ánimo sin cambiar tus gustos |
| `/gustos` | Actualiza géneros y artistas sin borrar tus 👍 |
| `/cancelar` | Pausa la sesión |

Después de las tarjetas también puedes escribir cómo te sientes y el bot vuelve a analizarte.

---

## 📺 Cuota de YouTube

YouTube da **10.000 unidades diarias gratis** y cada búsqueda cuesta **100**. Para que alcancen:

- Cada búsqueda se guarda **7 días** en `cache_youtube.json`. Repetirla no cuesta nada.
- El bot lleva la cuenta del día y se detiene en `YOUTUBE_LIMITE_UNIDADES` (9.000 por defecto).
- Si la cuota se acaba, el botón ▶️ abre una búsqueda normal de YouTube (gratis) y la tarjeta usa una portada genérica.
- Con `YOUTUBE_MODO_AHORRO=1` solo se gastan unidades en géneros que Last.fm no conoce bien.

La consola muestra cuántas unidades se van usando: `📺 YouTube +100 unidades (...). Hoy: 300/9000`.

---

## ⚠️ Limitaciones

- **Sin base de datos:** los gustos y los 👍/👎 viven en memoria. Si reinicias el bot, cada usuario debe usar `/start` de nuevo.
- Last.fm tiene pocas etiquetas de ánimo para música latina. Por eso el matiz emocional en esos géneros depende de la búsqueda combinada en YouTube.
- El modelo de emociones funciona mejor con frases completas que con una sola palabra.
