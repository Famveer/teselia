from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional


class UnreadableDocument(ValueError):
    """El documento no se puede aprovechar (p. ej. escaneo ilegible). code lo guarda el catálogo (error_code)
    para que el frontend muestre un aviso concreto y el usuario suba otra copia."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Section:
    """Parte del documento con su origen (página de un PDF, hoja de un Excel...). El texto va en Markdown
    (las tablas como tablas Markdown) y metadata se copia a cada fragmento (p. ej. para citar la página)."""
    text: str
    metadata: Dict = field(default_factory=dict)


@dataclass
class ReadResult:
    sections: List[Section]
    # Resumen de la lectura (páginas, páginas con OCR, hojas, filas...): se guarda en el catálogo
    stats: Dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(s.text for s in self.sections)


@dataclass
class ReaderConfig:
    """Parámetros de lectura (valores de .env: OCR_*)."""
    ocr_languages: str
    ocr_dpi: int
    ocr_workers: int
    # Confianza mínima de Tesseract (0-100) para aceptar el texto de una página escaneada
    ocr_min_confidence: float
    # Porcentaje mínimo de páginas legibles (de todo el documento): por debajo, el documento se rechaza
    ocr_min_legible_percent: float
    # Una página tiene texto digital válido (si no, OCR) con estos mínimos de caracteres y palabras,
    # y como mucho esta proporción de símbolos
    min_chars: int
    min_words: int
    max_symbol_ratio: float
    # Progreso: función(mensaje) que llama el lector durante documentos largos
    progress: Optional[Callable[[str], None]] = None

    @classmethod
    def from_settings(cls, progress: Optional[Callable[[str], None]] = None) -> "ReaderConfig":
        # Import local: los lectores se pueden usar sin la configuración del servicio (tests)
        from service.config import settings
        return cls(ocr_languages=settings.OCR_LANGUAGES, ocr_dpi=settings.OCR_DPI, ocr_workers=settings.OCR_WORKERS,
                   ocr_min_confidence=settings.OCR_MIN_CONFIDENCE,
                   ocr_min_legible_percent=settings.OCR_MIN_LEGIBLE_PERCENT,
                   min_chars=settings.OCR_MIN_CHARS, min_words=settings.OCR_MIN_WORDS,
                   max_symbol_ratio=settings.OCR_MAX_SYMBOL_RATIO, progress=progress)

    def report(self, message: str) -> None:
        if self.progress:
            self.progress(message)


class BaseReader(ABC):
    """Lector de un formato. Cada subclase implementa read() y devuelve el texto en secciones."""

    def __init__(self, config: ReaderConfig):
        self.config = config

    @abstractmethod
    def read(self, path: str, extension: str) -> ReadResult:
        """Lee el archivo (extension permite a un lector atender varios formatos, p. ej. .csv y .tsv)."""
