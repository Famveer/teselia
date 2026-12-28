import re
import unicodedata
from typing import Optional

from service.rag.config import RagConfig


class QuestionValidator:
    """Primer paso del grafo: saludos/despedidas y preguntas no válidas (muy cortas, muy largas o sin letras)."""

    # Letras mínimas para considerar que hay una pregunta (no solo números o símbolos)
    MIN_LETTERS = 3

    def __init__(self, config: RagConfig):
        self.config = config

    @staticmethod
    def normalize(text: str) -> str:
        """Minúsculas y sin tildes (¿Qué tal? → que tal)."""
        text = unicodedata.normalize("NFKD", text.lower())
        return "".join(c for c in text if not unicodedata.combining(c))

    def small_talk(self, question: str) -> Optional[str]:
        """'greeting' o 'closing' si el mensaje está formado SOLO por palabras de saludo o despedida
        ("hola", "buenas tardes", "muchas gracias"). "Hola, ¿cuál es la tasa?" es una pregunta."""
        words = re.findall(r"[a-z]+", self.normalize(question))
        if not words:
            return None
        if all(w in self.config.closing_words for w in words):
            return "closing"
        if all(w in self.config.greeting_words | self.config.closing_words for w in words):
            return "greeting"
        return None

    def is_valid(self, question: str) -> bool:
        text = question.strip()
        letters = sum(c.isalpha() for c in text)
        return (self.config.min_question_chars <= len(text) <= self.config.max_question_chars
                and letters >= self.MIN_LETTERS)
