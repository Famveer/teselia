"""Fragmentación por tokens (CHUNK_TYPE=tokens): CHUNK_SIZE tokens con CHUNK_OVERLAP de solapamiento.

1. Divide el texto respetando su estructura: párrafos → líneas → frases → palabras (y, en último caso,
   por tokens), hasta que cada trozo quepa en CHUNK_SIZE.
2. Junta trozos consecutivos mientras quepan en CHUNK_SIZE (medido con el tokenizador del modelo).
3. Cada fragmento empieza con los últimos ~CHUNK_OVERLAP tokens del anterior, para no perder el contexto
   de una idea que quedó cortada entre dos fragmentos.
Los fragmentos pueden abarcar varias secciones (p. ej. páginas cortas): su metadata lista todas.
"""
from typing import Dict, List, Tuple

from service.chunks.base import Chunk, Chunker, Section

# Trozo de texto con el origen de su sección
Piece = Tuple[str, Dict]


@Chunker.register
class TokenChunker(Chunker):
    TYPE = "tokens"
    # De mayor a menor: párrafos, líneas, frases, palabras
    SEPARATORS = ("\n\n", "\n", ". ", " ")

    def split(self, sections: List[Section]) -> List[Chunk]:
        pieces: List[Piece] = []
        for section in sections:
            pieces += [(text, section.metadata) for text in self._pieces(section.text + "\n\n", 0)]
        return self._merge(pieces)

    def _pieces(self, text: str, level: int) -> List[str]:
        """Trozos de como mucho `size` tokens, cortando por el separador más grande posible.
        Los separadores se conservan al final de cada trozo: juntar los trozos reproduce el texto."""
        if not text.strip():
            return []
        if self.counter.count(text) <= self.size:
            return [text]
        if level >= len(self.SEPARATORS):
            return self.counter.split(text, self.size)
        separator = self.SEPARATORS[level]
        parts = text.split(separator)
        result = []
        for i, part in enumerate(parts):
            piece = part + separator if i < len(parts) - 1 else part
            result += self._pieces(piece, level + 1)
        return result

    def _merge(self, pieces: List[Piece]) -> List[Chunk]:
        chunks: List[Chunk] = []
        current: List[Piece] = []
        text = ""
        for piece in pieces:
            candidate = text + piece[0]
            if current and self.counter.count(candidate) > self.size:
                chunks.append(self._chunk(text, current))
                overlap = self.counter.tail(text, self.overlap) if self.overlap else ""
                # El solapamiento hereda el origen del último trozo del fragmento anterior
                current = ([(overlap, current[-1][1])] if overlap.strip() else []) + [piece]
                text = overlap + piece[0]
                if self.counter.count(text) > self.size:  # el solapamiento no cabe con este trozo
                    current, text = [piece], piece[0]
            else:
                current.append(piece)
                text = candidate
        if text.strip():
            chunks.append(self._chunk(text, current))
        return chunks

    def _chunk(self, text: str, pieces: List[Piece]) -> Chunk:
        content = text.strip()
        return Chunk(content, self.counter.count(content), self._merge_metadata(pieces))

    @staticmethod
    def _merge_metadata(pieces: List[Piece]) -> Dict:
        """{"page": 3} + {"page": 4} → {"page": [3, 4]} (valores distintos, en orden)."""
        merged: Dict[str, list] = {}
        for _, metadata in pieces:
            for key, value in metadata.items():
                values = merged.setdefault(key, [])
                if value not in values:
                    values.append(value)
        return merged
