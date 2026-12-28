"""Idiomas de la CLI y la API: inglés, español y portugués.

En el código los textos van en español, con sus valores con nombre: _("No existe el despliegue {name}", name=x).
locales/en.json y locales/pt.json los traducen (la clave es el texto en español; si falta, queda en español).
Idioma: TESELIA_LANG (.env o entorno); si no, el del sistema (LANG) en la CLI y Accept-Language en la API (por
petición); si no es español ni portugués, inglés.
"""
import contextvars
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

LANGS = ("en", "es", "pt")
LOCALES = Path(__file__).resolve().parent / "locales"
_current: contextvars.ContextVar = contextvars.ContextVar("teselia_lang", default=None)


def detect(value: Optional[str]) -> Optional[str]:
    """Idioma de "pt_BR.UTF-8", "es-PE,es;q=0.9,en;q=0.8"...: el primero que Teselia tenga."""
    for part in (value or "").replace("_", "-").split(","):
        code = part.split(";")[0].strip()[:2].lower()
        if code in LANGS:
            return code
    return None


def system() -> str:
    """El del entorno: TESELIA_LANG o el del sistema; inglés si no es uno de LANGS."""
    return (detect(os.getenv("TESELIA_LANG")) or detect(os.getenv("LC_ALL")) or detect(os.getenv("LC_MESSAGES"))
            or detect(os.getenv("LANG")) or "en")


def use(lang: Optional[str]) -> None:
    """Fija el idioma de esta ejecución (CLI) o de esta petición (API: va en su contexto). Sin idioma, el del
    sistema; uno que Teselia no tiene (p. ej. fr), inglés."""
    _current.set((detect(lang) or "en") if lang else system())


def lang() -> str:
    return _current.get() or system()


@lru_cache(maxsize=None)
def _catalog(code: str) -> dict:
    """Los mensajes ({code}.json) y los textos del catálogo (catalog.{code}.json)."""
    paths = [LOCALES / f"{code}.json", LOCALES / f"catalog.{code}.json"]
    return {k: v for path in paths if path.is_file() for k, v in json.loads(path.read_text(encoding="utf-8")).items()}


def _(text: str, **values) -> str:
    code = lang()
    if code != "es":
        text = _catalog(code).get(text, text)
    return text.format(**values) if values else text


def localize(value):
    """Copia con los title y description traducidos: los textos del catálogo, que se traducen al mostrarlos (la API
    carga el catálogo una vez y cada petición trae su idioma). Uno sin traducción queda en español."""
    # ponytail: solo las traducciones de teselia/locales; un catálogo propio (TESELIA_CATALOG_DIR) se ve en español
    if isinstance(value, dict):
        return {k: _(v) if k in ("title", "description") and isinstance(v, str) else localize(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [localize(v) for v in value]
    return value
