import os
from dotenv import load_dotenv

# Cargar variables desde el archivo .env
load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
LASTFM_API_KEY = os.getenv("LASTFM_API_KEY")
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")

LASTFM_BASE_URL = "http://ws.audioscrobbler.com/2.0/"
YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"

# Cantidad fija de canciones por entrega
NUM_RECOMENDACIONES = 3

# Nombres amigables en español para mostrar al usuario
EMOCIONES_LABEL = {
    "alegria": "Alegría 😊",
    "tristeza": "Tristeza 😢",
    "enojo": "Enojo 😠",
    "miedo": "Miedo 😨",
    "neutralidad": "Neutralidad 😐",
    "sorpresa": "Sorpresa 😲",
    "tranquilidad": "Tranquilidad 😌",
    "estres": "Estrés 😫",
    "cansancio": "Cansancio 😴",
}

# Mapeo desde la salida cruda de pysentimiento hacia nuestras categorías
PYSENTIMIENTO_MAP = {
    "joy": "alegria",
    "sadness": "tristeza",
    "anger": "enojo",
    "fear": "miedo",
    "neutral": "neutralidad",
    "surprise": "sorpresa",
    "disgust": "enojo",  # Se agrupa en enojo para mantener las 6 categorías iniciales
}

# Matriz de traducción: (Emoción, Estrategia) -> Tags de Last.fm + textos de Ambiente y Motivo
# Estrategias: "acompanar" (mantener/validar) vs "cambiar" (modular/transformar)
MAPEO_MUSICAL = {
    "alegria": {
        "acompanar": {
            "tags": ["happy", "upbeat", "feel good", "dance"],
            "ambiente": "Alegre, vibrante y lleno de energía positiva",
            "motivo": "Mantiene y celebra tu buen estado de ánimo actual.",
        },
        "cambiar": {
            "tags": ["chill", "ambient", "acoustic", "calm"],
            "ambiente": "Sereno, suave y relajado",
            "motivo": "Te ayuda a bajar revoluciones y disfrutar un momento de calma.",
        },
    },
    "tristeza": {
        "acompanar": {
            "tags": ["sad", "melancholic", "acoustic", "piano"],
            "ambiente": "Melancólico, íntimo y emotivo",
            "motivo": "Acompaña tus sentimientos con una melodía empática y reflexiva.",
        },
        "cambiar": {
            "tags": ["happy", "uplifting", "energetic", "feel good"],
            "ambiente": "Luminoso, optimista y motivador",
            "motivo": "Busca levantar tu ánimo y aportar energía positiva.",
        },
    },
    "enojo": {
        "acompanar": {
            "tags": ["rock", "metal", "intense", "punk"],
            "ambiente": "Intenso, potente y catártico",
            "motivo": "Permite canalizar y liberar la tensión acumulada.",
        },
        "cambiar": {
            "tags": ["calm", "chill", "ambient", "instrumental"],
            "ambiente": "Tranquilo, pausado y armonioso",
            "motivo": "Ayuda a reducir la tensión y recuperar la calma.",
        },
    },
    "miedo": {
        "acompanar": {
            "tags": ["dark", "atmospheric", "soundtrack", "ambient"],
            "ambiente": "Introspectivo, envolvente y profundo",
            "motivo": "Conecta con tu estado emocional desde una atmósfera reflexiva.",
        },
        "cambiar": {
            "tags": ["uplifting", "hopeful", "warm", "acoustic"],
            "ambiente": "Cálido, reconfortante y seguro",
            "motivo": "Transmite tranquilidad y sensación de bienestar.",
        },
    },
    "neutralidad": {
        "acompanar": {
            "tags": ["indie", "chill", "alternative", "pop"],
            "ambiente": "Equilibrado, fluido y agradable",
            "motivo": "Acompaña tu momento actual sin alterar tu ritmo.",
        },
        "cambiar": {
            "tags": ["energetic", "upbeat", "dance", "funk"],
            "ambiente": "Dinámico, rítmico y estimulante",
            "motivo": "Le da un impulso extra de energía a tu día.",
        },
    },
    "sorpresa": {
        "acompanar": {
            "tags": ["experimental", "electronic", "indie", "energetic"],
            "ambiente": "Fresco, dinámico y expresivo",
            "motivo": "Acompaña la intensidad y novedad de lo que estás sintiendo.",
        },
        "cambiar": {
            "tags": ["calm", "acoustic", "lo-fi", "chill"],
            "ambiente": "Estable, suave y acogedor",
            "motivo": "Brinda un espacio de serenidad para asimilar el momento.",
        },
    },
    "tranquilidad": {
        "acompanar": {
            "tags": ["chill", "lo-fi", "ambient", "acoustic"],
            "ambiente": "Paz, suavidad y armonía",
            "motivo": "Conserva la calma y el equilibrio que ya tienes.",
        },
        "cambiar": {
            "tags": ["energetic", "upbeat", "pop", "rock"],
            "ambiente": "Activo, alegre y estimulante",
            "motivo": "Te activa suavemente si buscas subir tu nivel de energía.",
        },
    },
    "estres": {
        "acompanar": {
            "tags": ["intense", "electronic", "post-rock", "dramatic"],
            "ambiente": "Envolvente y de alta concentración",
            "motivo": "Canaliza el ritmo acelerado de tu mente.",
        },
        "cambiar": {
            "tags": ["relaxing", "ambient", "piano", "chill"],
            "ambiente": "Relajante, pausado y libre de tensión",
            "motivo": "Diseñado para ayudarte a desconectar y aliviar el estrés.",
        },
    },
    "cansancio": {
        "acompanar": {
            "tags": ["sleep", "ambient", "soft", "acoustic"],
            "ambiente": "Suave, lento y reconfortante",
            "motivo": "Acompaña tu descanso sin exigir atención ni energía.",
        },
        "cambiar": {
            "tags": ["energetic", "upbeat", "workout", "rock"],
            "ambiente": "Vibrante, rítmico y revitalizante",
            "motivo": "Busca recargarte de energía y combatir el agotamiento.",
        },
    },
}