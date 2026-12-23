"""Codificación de archivos de texto (la usan los lectores de texto y CSV)."""
import codecs

import chardet


def detect_encoding(data: bytes, sample_bytes: int = 100_000) -> str:
    """Codificación según los primeros sample_bytes (suficiente y rápido incluso en archivos grandes).

    UTF-8 primero: si la muestra es UTF-8 válido, lo es (un texto con acentos en otra codificación casi nunca lo
    parece). chardet solo si no: en textos cortos con pocos acentos confunde UTF-8 con Latin-1 ("atención" →
    "atenciÃ³n"). utf-8-sig también quita el BOM si lo hay."""
    sample = data[:sample_bytes]
    try:
        # final=False: un carácter cortado al final de la muestra no es un error
        codecs.getincrementaldecoder("utf-8")().decode(sample, final=False)
        return "utf-8-sig"
    except UnicodeDecodeError:
        return chardet.detect(sample)["encoding"] or "utf-8"


def detect_file_encoding(path: str, sample_bytes: int = 100_000) -> str:
    with open(path, "rb") as f:
        return detect_encoding(f.read(sample_bytes), sample_bytes)
