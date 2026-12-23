"""Configuración de Teselia: .env de la raíz (plantilla: .env.example); las variables del entorno mandan."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Settings:

    def __init__(self, env_file: Path = ROOT / ".env"):
        values = {}
        if env_file.is_file():
            for line in env_file.read_text().splitlines():
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    values[key.strip()] = value.strip()

        def get(key: str, default: str) -> str:
            return os.getenv(key, values.get(key, default))

        # Rutas relativas a la raíz del repositorio
        self.catalog_dir = ROOT / get("TESELIA_CATALOG_DIR", "catalog")
        self.deployments_dir = ROOT / get("TESELIA_DEPLOYMENTS_DIR", "deployments")
        # Interfaz del host donde se publican los puertos (127.0.0.1 = solo esta máquina)
        self.bind = get("TESELIA_BIND", "127.0.0.1")
        # Host que va en la ficha de conexión
        self.public_host = get("TESELIA_PUBLIC_HOST", "localhost")
