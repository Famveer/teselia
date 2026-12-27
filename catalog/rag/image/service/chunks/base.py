"""Base de los fragmentadores (chunkers).

Cada tipo es una subclase registrada con @Chunker.register y un nombre. Incluido: tokens (service/chunks/tokens.py).
Todos miden en tokens del modelo de embeddings (chunk_size / chunk_overlap). Para añadir un tipo nuevo:

    # service/chunks/mi_tipo.py
    @Chunker.register
    class MiChunker(Chunker):
        TYPE = "mi_tipo"
        def split(self, sections): ...

e importarlo en service/chunks/__init__.py.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import ClassVar, Dict, List, Type

from service.chunks.tokenizer import TokenCounter


@dataclass
class Section:
    """Parte del documento con su origen (página de un PDF, hoja de un Excel...), tal como la devuelve el reader. El
    texto va en Markdown (las tablas como tablas Markdown) y metadata se copia a cada fragmento (p. ej. para citar la
    página)."""
    text: str
    metadata: Dict = field(default_factory=dict)


@dataclass
class Chunk:
    content: str
    token_count: int
    # Origen del fragmento, p. ej. {"page": [3, 4]} (páginas que abarca) o {"sheet": ["Ventas"]}
    metadata: Dict = field(default_factory=dict)


class Chunker(ABC):
    TYPE: ClassVar[str] = ""
    # Tipos registrados: nombre → clase
    _types: ClassVar[Dict[str, Type["Chunker"]]] = {}

    def __init__(self, counter: TokenCounter, size: int, overlap: int, **options):
        """options: parámetros propios de cada tipo (p. ej. markdown_headers); los demás tipos los ignoran."""
        if size <= 0 or not 0 <= overlap < size:
            raise ValueError(f"Fragmentación no válida: chunk_size={size}, chunk_overlap={overlap} "
                             "(el solapamiento debe ser menor que el tamaño)")
        self.counter, self.size, self.overlap, self.options = counter, size, overlap, options

    @abstractmethod
    def split(self, sections: List[Section]) -> List[Chunk]:
        """Secciones del documento → fragmentos de como mucho `size` tokens."""

    def params(self) -> Dict:
        """Parámetros usados (se guardan en el documento para saber cómo se fragmentó)."""
        return {"type": self.TYPE, "size": self.size, "overlap": self.overlap}

    def _fit(self, text: str, metadata: Dict) -> List[Chunk]:
        """Fragmento(s) de como mucho `size` tokens: garantía para TEI, que recorta sin avisar lo que sobra."""
        text = text.strip()
        if not text:
            return []
        count = self.counter.count(text)
        if count <= self.size:
            return [Chunk(text, count, metadata)]
        return [Chunk(part.strip(), self.counter.count(part.strip()), metadata)
                for part in self.counter.split(text, self.size) if part.strip()]

    # ===================== Registro de tipos =====================
    @classmethod
    def register(cls, chunker: Type["Chunker"]) -> Type["Chunker"]:
        cls._types[chunker.TYPE] = chunker
        return chunker

    @classmethod
    def available_types(cls) -> List[str]:
        return sorted(cls._types)

    @classmethod
    def create(cls, chunk_type: str, counter: TokenCounter, size: int, overlap: int, **options) -> "Chunker":
        if chunk_type not in cls._types:
            raise ValueError(f"Tipo de fragmentación desconocido: {chunk_type} "
                             f"(disponibles: {', '.join(cls.available_types())})")
        return cls._types[chunk_type](counter, size, overlap, **options)
