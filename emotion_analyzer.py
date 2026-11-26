from pysentimiento import create_analyzer
from config import PYSENTIMIENTO_MAP, EMOCIONES_LABEL

# Cargamos el modelo preentrenado una sola vez al iniciar el programa
# para evitar demoras en cada mensaje que envíe el usuario.
print("🔄 Cargando modelo NLP de emociones (RoBERTuito / pysentimiento)...")
_emotion_analyzer = create_analyzer(task="emotion", lang="es")
print("✅ Modelo de reconocimiento emocional listo.")


def analizar_emocion(texto: str) -> dict:
    """
    Analiza un texto en español mediante NLP y devuelve:
    - emocion_clave: clave interna (ej. 'tristeza', 'alegria')
    - emocion_label: nombre amigable con emoji (ej. 'Tristeza 😢')
    - confianza: porcentaje de seguridad del modelo (0 a 100)
    - probabilidades: diccionario completo con el puntaje de cada clase
    """
    if not texto or not texto.strip():
        return {
            "emocion_clave": "neutralidad",
            "emocion_label": EMOCIONES_LABEL["neutralidad"],
            "confianza": 100,
            "probabilidades": {},
        }

    # Ejecutar inferencia con el modelo Transformer
    resultado = _emotion_analyzer.predict(texto.strip())

    # Salida cruda en inglés ('joy', 'sadness', 'anger', 'fear', 'surprise', 'disgust', 'neutral')
    clase_cruda = resultado.output
    probabilidades_crudas = resultado.probas

    # Mapear hacia nuestras categorías definidas en config.py
    emocion_clave = PYSENTIMIENTO_MAP.get(clase_cruda, "neutralidad")
    emocion_label = EMOCIONES_LABEL.get(emocion_clave, "Neutralidad 😐")

    # Obtener la probabilidad más alta y convertirla a porcentaje entero
    prob_maxima = max(probabilidades_crudas.values()) if probabilidades_crudas else 0.0
    confianza = int(round(prob_maxima * 100))

    return {
        "emocion_clave": emocion_clave,
        "emocion_label": emocion_label,
        "confianza": confianza,
        "probabilidades": probabilidades_crudas,
    }


# ─── Bloque de prueba rápida ──────────────────────────────────────────────────
if __name__ == "__main__":
    frases_prueba = [
        "Hoy me fue súper bien en la exposición del SENA, estoy muy contento",
        "La verdad me siento muy desanimado y sin ganas de hacer nada",
        "Qué rabia cuando el código falla y no dice por qué",
        "Tengo algo de susto por la sustentación de mañana",
        "Qué sorpresa verte por aquí",
        "Acabo de llegar a la casa y voy a tomar agua",
    ]

    print("\n🧠 Probando reconocimiento emocional en español:\n")
    for frase in frases_prueba:
        analisis = analizar_emocion(frase)
        print(f"Texto: '{frase}'")
        print(f"  -> Detectado: {analisis['emocion_label']} (Confianza: {analisis['confianza']}%)\n")