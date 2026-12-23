"""Documentos de texto: Word .docx (python-docx) y OpenDocument .odt (odfpy), con títulos y tablas en Markdown, en
orden; y Word .doc antiguo (antiword)."""
import subprocess

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from odf import teletype
from odf.opendocument import load as load_odf
from odf.table import TableCell, TableRow

from service.readers.base import BaseReader, ReadResult, Section
from service.utils.tables import markdown_table


class DocxReader(BaseReader):

    def read(self, path: str, extension: str) -> ReadResult:
        doc = Document(path)
        parts, tables = [], 0
        for element in doc.element.body:
            if element.tag.endswith("}p"):
                text = self._paragraph(Paragraph(element, doc))
                if text:
                    parts.append(text)
            elif element.tag.endswith("}tbl"):
                table = markdown_table([[cell.text for cell in row.cells] for row in Table(element, doc).rows])
                if table:
                    parts.append(table)
                    tables += 1
        text = "\n\n".join(parts)
        return ReadResult([Section(text)] if text.strip() else [],
                          {"paragraphs": len(parts) - tables, "tables": tables})

    @staticmethod
    def _paragraph(paragraph: Paragraph) -> str:
        """Párrafo; los títulos (estilos Heading N / Title) como encabezados Markdown."""
        text = paragraph.text.strip()
        style = (paragraph.style.name or "") if paragraph.style is not None else ""
        if text and style.startswith("Heading"):
            level = style.replace("Heading", "").strip()
            return "#" * (int(level) if level.isdigit() else 1) + " " + text
        if text and style == "Title":
            return "# " + text
        return text


class DocReader(BaseReader):
    """Word antiguo (.doc, anterior a 2007) con antiword."""

    # Tiempo máximo de antiword por documento (segundos)
    TIMEOUT_SECONDS = 300

    def read(self, path: str, extension: str) -> ReadResult:
        try:
            result = subprocess.run(["antiword", "-w", "0", path], capture_output=True, text=True, check=True,
                                    timeout=self.TIMEOUT_SECONDS)
        except subprocess.CalledProcessError as e:
            raise ValueError(f"No se pudo leer el .doc: {e.stderr.strip() or 'formato no reconocido'}")
        text = result.stdout.strip()
        return ReadResult([Section(text)] if text else [], {"words": len(text.split())})


class OdtReader(BaseReader):
    """OpenDocument (.odt, LibreOffice): párrafos, títulos (como encabezados Markdown), listas y tablas, en orden."""

    def read(self, path: str, extension: str) -> ReadResult:
        parts, tables = [], 0
        for kind, element in self._blocks(load_odf(path).text):
            if kind == "table":
                rows = [[teletype.extractText(cell).strip() for cell in row.getElementsByType(TableCell)]
                        for row in element.getElementsByType(TableRow)]
                table = markdown_table(rows)
                if table:
                    parts.append(table)
                    tables += 1
                continue
            text = teletype.extractText(element).strip()
            if not text:
                continue
            if kind == "h":
                level = str(element.getAttribute("outlinelevel") or "1")
                text = "#" * (int(level) if level.isdigit() else 1) + " " + text
            elif kind == "item":
                text = "- " + text
            parts.append(text)
        text = "\n\n".join(parts)
        return ReadResult([Section(text)] if text.strip() else [],
                          {"paragraphs": len(parts) - tables, "tables": tables})

    @classmethod
    def _blocks(cls, node, in_list: bool = False):
        """(tipo, elemento) del cuerpo en orden: "p", "h", "item" (párrafo de una lista) o "table"; entra en
        secciones y listas (también anidadas)."""
        for child in node.childNodes:
            name = getattr(child, "qname", (None, None))[1]
            if name in ("p", "h"):
                yield ("item" if in_list else name), child
            elif name == "table":
                yield "table", child
            elif name in ("list", "list-item"):
                yield from cls._blocks(child, in_list=True)
            elif name == "section":
                yield from cls._blocks(child, in_list)
