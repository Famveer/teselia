"""Lectura de documentos: elige el lector según la extensión. Los formatos admitidos (extensión → tipo MIME) están
en service/formats.py, la única lista (también la publica GET /v1/formats)."""
import importlib
from typing import Dict

from service.formats import FORMATS, extensions
from service.readers.base import BaseReader, ReaderConfig, ReadResult


class DocumentReader:

    # extensión → lector (módulo:clase). Se importan al usarlos: la API no carga PyMuPDF, pandas ni Tesseract
    READERS: Dict[str, str] = {
        ".pdf": "service.readers.formats.pdf_reader:PDFReader",
        ".docx": "service.readers.formats.word_reader:DocxReader",
        ".doc": "service.readers.formats.word_reader:DocReader",
        ".odt": "service.readers.formats.word_reader:OdtReader",
        ".pptx": "service.readers.formats.presentation_reader:PptxReader",
        ".xlsx": "service.readers.formats.spreadsheet_reader:ExcelReader",
        ".xls": "service.readers.formats.spreadsheet_reader:ExcelReader",
        ".csv": "service.readers.formats.spreadsheet_reader:CsvReader",
        ".tsv": "service.readers.formats.spreadsheet_reader:CsvReader",
        ".txt": "service.readers.formats.text_reader:TextReader",
        ".md": "service.readers.formats.text_reader:TextReader",
    }
    assert set(READERS) == set(FORMATS), "py/formats.py y DocumentReader.READERS deben tener las mismas extensiones"

    def __init__(self, config: ReaderConfig):
        self.config = config

    def reader_for(self, extension: str) -> BaseReader:
        extension = extension.lower()
        if extension not in self.READERS:
            raise ValueError(f"Formato no soportado: {extension} (soportados: {', '.join(extensions())})")
        module_name, class_name = self.READERS[extension].split(":")
        return getattr(importlib.import_module(module_name), class_name)(self.config)

    def read(self, path: str, extension: str) -> ReadResult:
        return self.reader_for(extension).read(path, extension.lower())
