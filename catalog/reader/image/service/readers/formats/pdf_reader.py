"""PDF: texto digital (con tablas en Markdown) y OCR con Tesseract para las páginas escaneadas.

Por página: se extrae el texto digital; si no alcanza los umbrales de ReaderConfig (página escaneada o
casi vacía), se aplica OCR. PyMuPDF no admite hilos: las páginas se leen y renderizan en orden y solo
Tesseract (un proceso por página) corre en paralelo (OCR_WORKERS).

Calidad del OCR: Tesseract da una confianza (0-100) por palabra. Una página con texto pero con confianza
media menor que OCR_MIN_CONFIDENCE es ilegible: su texto se descarta (no se indexa basura). Si las páginas
legibles (de todo el documento) son menos que OCR_MIN_LEGIBLE_PERCENT, el documento se rechaza
(UnreadableDocument); si no, las ilegibles se omiten y quedan en illegible_pages.
"""
import io
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Dict, List, Tuple

import fitz  # PyMuPDF
import pytesseract
from PIL import Image

from service.readers.base import BaseReader, ReadResult, Section, UnreadableDocument
from service.utils.tables import markdown_table

Box = Tuple[float, float, float, float]


@dataclass
class OcrResult:
    text: str
    confidence: float  # media de la página (0-100), ponderada por la longitud de cada palabra
    words: int


class PDFReader(BaseReader):

    # Páginas renderizadas en memoria a la vez, por cada hilo de OCR (una página a 300 ppp ≈ 25 MB)
    PAGES_PER_OCR_WORKER = 2
    # Páginas ilegibles que se listan en el mensaje de error
    MAX_LISTED_PAGES = 10

    def read(self, path: str, extension: str) -> ReadResult:
        doc = fitz.open(path)
        try:
            total = len(doc)
            pages: Dict[int, str] = {}
            needs_ocr: List[int] = []
            for i, page in enumerate(doc):
                pages[i] = self._digital_page(page)
                if not self._is_meaningful(pages[i]):
                    needs_ocr.append(i)
                if (i + 1) % 20 == 0:
                    self.config.report(f"Leyendo PDF: página {i + 1}/{total}")
            ocr_stats = self._apply_ocr(doc, pages, needs_ocr) if needs_ocr else {}
            sections = [Section(pages[i], {"page": i + 1}) for i in range(total) if pages[i].strip()]
            stats = {"pages": total, "ocr_pages": ocr_stats.get("ocr_pages", 0),
                     "empty_pages": total - len(sections)}
            if needs_ocr:
                stats.update(ocr_confidence=ocr_stats["ocr_confidence"], illegible_pages=ocr_stats["illegible_pages"])
            return ReadResult(sections, stats)
        finally:
            doc.close()

    # ===================== Texto digital =====================
    def _digital_page(self, page: fitz.Page) -> str:
        """Bloques de texto y tablas (Markdown) en orden de lectura (de arriba abajo)."""
        items: List[Tuple[float, str]] = []
        tables: List[Box] = []
        try:
            for table in page.find_tables().tables:
                rows = [[("" if cell is None else str(cell)) for cell in row] for row in table.extract()]
                if any(any(cell.strip() for cell in row) for row in rows):
                    tables.append(tuple(table.bbox))
                    items.append((table.bbox[1], markdown_table(rows)))
        except Exception:
            pass  # sin tablas: se usa solo el texto
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            box = tuple(block["bbox"])
            if any(self._overlaps(box, t) for t in tables):
                continue  # el texto de las tablas ya está en la tabla
            lines = ["".join(span.get("text", "") for span in line.get("spans", []))
                     for line in block.get("lines", [])]
            text = "\n".join(lines).strip()
            if text:
                items.append((box[1], text))
        items.sort(key=lambda item: item[0])
        return "\n\n".join(text for _, text in items)

    @staticmethod
    def _overlaps(a: Box, b: Box) -> bool:
        return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])

    @staticmethod
    def _text_quality(text: str) -> Tuple[int, int, float]:
        """(caracteres, palabras, proporción de símbolos) del texto."""
        stripped = text.strip()
        if not stripped:
            return 0, 0, 1.0
        words = len(re.findall(r"\b\w+\b", stripped))
        symbols = 1 - sum(c.isalnum() or c.isspace() for c in stripped) / len(stripped)
        return len(stripped), words, symbols

    def _is_meaningful(self, text: str) -> bool:
        chars, words, symbols = self._text_quality(text)
        return (chars >= self.config.min_chars and words >= self.config.min_words
                and symbols < self.config.max_symbol_ratio)

    # ===================== OCR =====================
    def _apply_ocr(self, doc: fitz.Document, pages: Dict[int, str], needs_ocr: List[int]) -> Dict:
        """OCR de las páginas sin texto digital válido. Reemplaza su texto en pages y devuelve el resumen."""
        config = self.config
        ocr_used, illegible = 0, []
        weighted, letters = 0.0, 0
        workers = max(config.ocr_workers, 1)
        batch_size = workers * self.PAGES_PER_OCR_WORKER
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for start in range(0, len(needs_ocr), batch_size):
                batch = needs_ocr[start:start + batch_size]
                images = [doc[i].get_pixmap(dpi=config.ocr_dpi).tobytes("png") for i in batch]
                for i, ocr in zip(batch, pool.map(self._ocr_image, images)):
                    if ocr.words == 0:
                        continue  # página en blanco (o solo imágenes): no es ilegible
                    if ocr.confidence < config.ocr_min_confidence:
                        illegible.append(i + 1)
                        if not self._is_meaningful(pages[i]):
                            pages[i] = ""  # ni digital ni OCR: no se indexa basura
                        continue
                    # OCR si da texto válido; si no, lo que haya (digital u OCR) con más palabras
                    if self._is_meaningful(ocr.text) or ocr.words > self._text_quality(pages[i])[1]:
                        pages[i] = ocr.text
                        ocr_used += 1
                        weighted += ocr.confidence * len(ocr.text)
                        letters += len(ocr.text)
                config.report(f"OCR: {min(start + batch_size, len(needs_ocr))}/{len(needs_ocr)} páginas escaneadas")

        total = len(doc)
        if illegible and (total - len(illegible)) * 100 < config.ocr_min_legible_percent * total:
            raise UnreadableDocument(
                "illegible",
                f"Documento ilegible: {len(illegible)} de {total} páginas no se pudieron leer "
                f"con suficiente calidad (páginas {self._page_list(illegible)}). Sube un escaneo más nítido: "
                "300 ppp o más, bien iluminado, sin sombras ni inclinación.")
        return {"ocr_pages": ocr_used, "illegible_pages": illegible,
                "ocr_confidence": round(weighted / letters, 1) if letters else None}

    def _ocr_image(self, png: bytes) -> OcrResult:
        """Una sola pasada de Tesseract: palabras con su confianza y posición (bloque, párrafo, línea),
        con las que se reconstruye el texto respetando párrafos y líneas."""
        data = pytesseract.image_to_data(Image.open(io.BytesIO(png)), lang=self.config.ocr_languages,
                                         output_type=pytesseract.Output.DICT)
        paragraphs: Dict[Tuple[int, int], Dict[int, List[str]]] = {}
        weighted, letters = 0.0, 0
        for i, word in enumerate(data["text"]):
            word, confidence = word.strip(), float(data["conf"][i])
            if not word or confidence < 0:
                continue
            lines = paragraphs.setdefault((data["block_num"][i], data["par_num"][i]), {})
            lines.setdefault(data["line_num"][i], []).append(word)
            weighted += confidence * len(word)
            letters += len(word)
        text = "\n\n".join("\n".join(" ".join(words) for words in lines.values()) for lines in paragraphs.values())
        return OcrResult(text, weighted / letters if letters else 0.0, len(text.split()))

    def _page_list(self, pages: List[int]) -> str:
        limit = self.MAX_LISTED_PAGES
        shown = ", ".join(str(p) for p in pages[:limit])
        return shown + (f" y {len(pages) - limit} más" if len(pages) > limit else "")
