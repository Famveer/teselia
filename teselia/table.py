"""Tablas de texto para la terminal (teselia status y la tabla de make test), con colores si es una terminal."""
import sys

COLOR = sys.stdout.isatty()
GREEN, RED, YELLOW, BOLD, DIM, RESET = (("\033[32m", "\033[31m", "\033[33m", "\033[1m", "\033[2m", "\033[0m")
                                        if COLOR else ("",) * 6)
OK, FAIL, WAIT, SKIP, STOP = "✔", "✘", "⧗", "↷", "■"
ICON_COLOR = {OK: GREEN, FAIL: RED, WAIT: YELLOW, SKIP: YELLOW, STOP: DIM}


def cut(text, width: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[:width - 1] + "…"


def print_table(headers, rows, colors=None) -> None:
    """rows: listas de texto (None = línea en blanco entre grupos); colors: por fila, {columna: color}. El color se
    pone después de alinear (sus códigos no cuentan en el ancho)."""
    data = [r for r in rows if r is not None]
    widths = [max(len(str(r[i])) for r in data + [headers]) for i in range(len(headers))]
    colors = iter(colors or [])

    def line(row, color=None):
        cells = [str(v).ljust(w) for v, w in zip(row, widths)]
        return "  ".join(f"{color[i]}{c}{RESET}" if color and color.get(i) else c for i, c in enumerate(cells)).rstrip()

    print(BOLD + line(headers) + RESET)
    print("  ".join("─" * w for w in widths))
    for row in rows:
        print() if row is None else print(line(row, next(colors, None)))
