"""PowerPoint (.pptx, python-pptx): una sección por diapositiva (título, texto, tablas y notas del orador), con su
número en la metadata ("slide") para citarla."""
from pptx import Presentation

from service.readers.base import BaseReader, ReadResult, Section
from service.utils.tables import markdown_table


class PptxReader(BaseReader):

    def read(self, path: str, extension: str) -> ReadResult:
        sections = []
        for number, slide in enumerate(Presentation(path).slides, 1):
            title = slide.shapes.title.text.strip() if slide.shapes.title is not None else ""
            parts = [f"## {title}"] if title else []
            for shape in slide.shapes:
                if shape == slide.shapes.title:
                    continue
                if shape.has_text_frame and shape.text_frame.text.strip():
                    parts.append(shape.text_frame.text.strip())
                elif shape.has_table:
                    table = markdown_table([[cell.text for cell in row.cells] for row in shape.table.rows])
                    if table:
                        parts.append(table)
            notes = slide.notes_slide.notes_text_frame.text.strip() if slide.has_notes_slide else ""
            if notes:
                parts.append(f"Notas: {notes}")
            if parts:
                sections.append(Section("\n\n".join(parts), {"slide": number}))
        return ReadResult(sections, {"slides": len(sections)})
