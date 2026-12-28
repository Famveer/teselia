"""Teselia: infraestructura de IA a demanda."""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("teselia")
except PackageNotFoundError:  # sin instalar (python3 -m teselia desde el repositorio)
    __version__ = "dev"
