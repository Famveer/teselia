"""Conteo de tokens con el tokenizador del modelo de embeddings (el mismo que usa TEI).

TEI recorta sin avisar las entradas más largas que el máximo del modelo (512 en multilingual-e5-base):
medir con su tokenizador garantiza que ningún fragmento pierda texto.
"""
from pathlib import Path
from typing import ClassVar, Dict, List, Tuple

from tokenizers import Tokenizer


class TokenCounter:

    # Contadores ya cargados por (modelo, caché): el worker lo precarga y cada trabajo lo hereda
    _loaded: ClassVar[Dict[Tuple[str, str], "TokenCounter"]] = {}
    # Caracteres en los que se busca un espacio para que el solapamiento empiece en una palabra completa
    WORD_BOUNDARY_CHARS = 40

    def __init__(self, tokenizer: Tokenizer):
        self.tokenizer = tokenizer
        # Sin recortar ni rellenar: se cuentan todos los tokens del texto
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()

    @classmethod
    def from_cache(cls, model: str, cache_dir: str) -> "TokenCounter":
        return cls(Tokenizer.from_file(str(cls.find_tokenizer_file(model, cache_dir))))

    @classmethod
    def shared(cls, model: str, cache_dir: str) -> "TokenCounter":
        """Contador compartido por el proceso (se carga una sola vez)."""
        key = (model, cache_dir)
        if key not in cls._loaded:
            cls._loaded[key] = cls.from_cache(model, cache_dir)
        return cls._loaded[key]

    @staticmethod
    def find_tokenizer_file(model: str, cache_dir: str) -> Path:
        """tokenizer.json del modelo en la caché de Hugging Face (formato hub: models--org--nombre/snapshots/<rev>/)."""
        repo = Path(cache_dir) / f"models--{model.replace('/', '--')}"
        ref = repo / "refs" / "main"
        candidates = [repo / "snapshots" / ref.read_text().strip() / "tokenizer.json"] if ref.is_file() else []
        candidates += sorted(repo.glob("snapshots/*/tokenizer.json"))
        for path in candidates:
            if path.is_file():
                return path
        raise FileNotFoundError(f"No está el tokenizador de {model} en {cache_dir}: lo descarga el componente "
                                "embeddings en la caché compartida (TESELIA_HF_CACHE)")

    def count(self, text: str) -> int:
        return len(self.tokenizer.encode(text, add_special_tokens=False).ids)

    def special_tokens(self) -> int:
        """Tokens que el modelo añade a cada entrada (<s> y </s> en e5)."""
        return len(self.tokenizer.encode("", add_special_tokens=True).ids)

    def split(self, text: str, max_tokens: int) -> List[str]:
        """Corta el texto en trozos de como mucho max_tokens (para textos sin separadores, p. ej. una tabla enorme)."""
        offsets = self.tokenizer.encode(text, add_special_tokens=False).offsets
        pieces = []
        for i in range(0, len(offsets), max_tokens):
            start = offsets[i][0] if i > 0 else 0
            end = offsets[i + max_tokens][0] if i + max_tokens < len(offsets) else len(text)
            pieces.append(text[start:end])
        return pieces

    def tail(self, text: str, max_tokens: int) -> str:
        """Últimos ~max_tokens del texto, empezando en una palabra completa (para el solapamiento)."""
        offsets = self.tokenizer.encode(text, add_special_tokens=False).offsets
        if len(offsets) <= max_tokens:
            return text
        start = offsets[-max_tokens][0]
        space = text.find(" ", start, start + self.WORD_BOUNDARY_CHARS)
        return text[space + 1:] if space >= 0 else text[start:]

