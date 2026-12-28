"""Texto plano y Markdown, con detección de la codificación."""
from service.readers.base import BaseReader, ReadResult, Section
from service.utils.encoding import detect_encoding


class TextReader(BaseReader):

    def read(self, path: str, extension: str) -> ReadResult:
        with open(path, "rb") as f:
            raw = f.read()
        text = raw.decode(detect_encoding(raw), errors="ignore").replace("\r\n", "\n").strip()
        return ReadResult([Section(text)] if text else [], {"lines": text.count("\n") + 1 if text else 0})
