import re


class ThinkFilter:
    """Quita los bloques <think>...</think> (razonamiento de modelos como Qwen3) del texto en streaming, aunque
    la etiqueta llegue partida entre dos fragmentos. Con --reasoning-parser vLLM ya lo separa; esto cubre los
    modelos que lo devuelven dentro del texto."""

    OPEN = re.compile(r"<\s*think\s*>", re.IGNORECASE)
    CLOSE = re.compile(r"<\s*/\s*think\s*>", re.IGNORECASE)
    # Caracteres que se retienen al final de cada fragmento por si son el principio de una etiqueta
    MAX_TAG_CHARS = 12

    def __init__(self):
        self.buffer = ""
        self.inside = False

    def feed(self, text: str) -> str:
        """Texto visible de este fragmento (puede ser "" mientras se espera a ver si empieza una etiqueta)."""
        self.buffer += text
        output = []
        while True:
            if self.inside:
                match = self.CLOSE.search(self.buffer)
                if not match:
                    # Se descarta el razonamiento, salvo el final por si es parte de </think>
                    self.buffer = self.buffer[-self.MAX_TAG_CHARS:]
                    break
                self.buffer = self.buffer[match.end():]
                self.inside = False
            else:
                match = self.OPEN.search(self.buffer)
                if match:
                    output.append(self.buffer[:match.start()])
                    self.buffer = self.buffer[match.end():]
                    self.inside = True
                    continue
                # Sin etiqueta: se entrega todo menos un posible principio de etiqueta al final
                cut = self.buffer.rfind("<")
                if cut >= 0 and len(self.buffer) - cut < self.MAX_TAG_CHARS:
                    output.append(self.buffer[:cut])
                    self.buffer = self.buffer[cut:]
                else:
                    output.append(self.buffer)
                    self.buffer = ""
                break
        return "".join(output)

    def flush(self) -> str:
        """Resto al terminar la respuesta (un razonamiento sin cerrar se descarta)."""
        rest = "" if self.inside else self.buffer
        self.buffer, self.inside = "", False
        return rest

    @classmethod
    def strip(cls, text: str) -> str:
        """Versión para un texto completo."""
        f = cls()
        return (f.feed(text) + f.flush()).strip()
