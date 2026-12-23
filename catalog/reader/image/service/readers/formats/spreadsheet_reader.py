"""Hojas de cálculo: CSV/TSV y Excel (XLSX/XLS). Cada fila se escribe como registro completo
(py/utils/tables.records_text): cualquier fragmento conserva el nombre de cada columna."""
import csv

import pandas as pd

from service.readers.base import BaseReader, ReadResult, Section
from service.utils.encoding import detect_file_encoding
from service.utils.tables import records_text


class SpreadsheetReader(BaseReader):
    """Base de CSV y Excel: filas del DataFrame → texto."""

    @staticmethod
    def _text(df: pd.DataFrame, title: str = None) -> str:
        df = df.dropna(how="all").dropna(axis=1, how="all")
        rows = ([None if pd.isna(v) else v for v in row] for row in df.itertuples(index=False))
        return records_text(list(df.columns), rows, title)


class CsvReader(SpreadsheetReader):
    """CSV (separador detectado: , ; | o tabulador) y TSV."""

    SEPARATORS = ",;\t|"
    # Caracteres analizados para detectar el separador
    SNIFF_CHARS = 20_000

    def read(self, path: str, extension: str) -> ReadResult:
        encoding = detect_file_encoding(path)
        separator = "\t" if extension == ".tsv" else self._separator(path, encoding)
        df = pd.read_csv(path, sep=separator, encoding=encoding, encoding_errors="ignore", engine="python", dtype=str)
        text = self._text(df)
        return ReadResult([Section(text)] if text.strip() else [], {"rows": len(df), "columns": len(df.columns)})

    def _separator(self, path: str, encoding: str) -> str:
        with open(path, encoding=encoding, errors="ignore") as f:
            sample = f.read(self.SNIFF_CHARS)
        try:
            return csv.Sniffer().sniff(sample, delimiters=self.SEPARATORS).delimiter
        except csv.Error:
            return ","


class ExcelReader(SpreadsheetReader):
    """XLSX (openpyxl) y XLS (xlrd): una sección por hoja."""

    def read(self, path: str, extension: str) -> ReadResult:
        sheets = pd.read_excel(path, sheet_name=None, dtype=str)
        sections = []
        for name, df in sheets.items():
            text = self._text(df, f"Hoja: {name}")
            if "\n" in text:  # algo más que el título de la hoja
                sections.append(Section(text, {"sheet": name}))
        return ReadResult(sections, {"sheets": len(sheets), "rows": sum(len(df) for df in sheets.values())})
