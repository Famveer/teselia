"""Tablas en texto (las usan los lectores de PDF, Word y hojas de cálculo)."""
from typing import Iterable, List, Optional


def clean_cell(value) -> str:
    """Celda en una línea (los saltos de línea romperían la tabla) y sin "|" (separador de columnas)."""
    return " ".join(str(value).split()).replace("|", "/") if value is not None else ""


def markdown_table(rows: List[List[str]]) -> str:
    """Filas (la primera es la cabecera) → tabla Markdown."""
    rows = [[clean_cell(c) for c in row] for row in rows if any(str(c).strip() for c in row)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def records_text(columns: List[str], rows: Iterable[Iterable], title: Optional[str] = None) -> str:
    """Cada fila como registro completo ("Columna: valor | Columna: valor"): cualquier fragmento, aunque
    venga del medio de la tabla, conserva el nombre de cada columna. Celdas vacías se omiten."""
    columns = [clean_cell(c) for c in columns]
    lines = [f"## {title}"] if title else []
    for row in rows:
        fields = [f"{col}: {clean_cell(value)}" for col, value in zip(columns, row) if clean_cell(value)]
        if fields:
            lines.append(" | ".join(fields))
    return "\n".join(lines)
