"""Formatos que el reader sabe leer: extensión → tipo MIME. Es la única lista: la usan los lectores
(service/readers/document_reader.py), el 415 de /v1/read y GET /v1/formats (para que los clientes no tengan copia)."""
from typing import Dict, Tuple

FORMATS: Dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


def extensions() -> Tuple[str, ...]:
    return tuple(FORMATS)


def is_supported(extension: str) -> bool:
    return extension.lower() in FORMATS
