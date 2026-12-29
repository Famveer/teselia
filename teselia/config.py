"""Configuración de Teselia: <TESELIA_HOME>/.env (plantilla: .env.example); las variables del entorno mandan.

TESELIA_HOME es la carpeta de datos (estado, despliegues, rutas del gateway, modelos y el .env). Por defecto: la del
repositorio si se trabaja en él (make install = pip install -e .) y ~/.teselia instalado con pip o pipx.
"""
import os
from pathlib import Path
from typing import Optional

PACKAGE = Path(__file__).resolve().parent


def home() -> Path:
    if os.getenv("TESELIA_HOME"):
        return Path(os.environ["TESELIA_HOME"]).expanduser().resolve()
    checkout = PACKAGE.parent
    return checkout if (checkout / "pyproject.toml").is_file() else Path.home() / ".teselia"


class Settings:

    def __init__(self, env_file: Optional[Path] = None):
        self.home = home()
        env_file = env_file or self.home / ".env"
        values = {}
        if env_file.is_file():
            for line in env_file.read_text().splitlines():
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    values[key.strip()] = value.strip()

        def get(key: str, default: str) -> str:
            return os.getenv(key, values.get(key, default))

        # Rutas relativas a TESELIA_HOME (o absolutas). El catálogo viene dentro del paquete
        catalog = get("TESELIA_CATALOG_DIR", "")
        self.catalog_dir = self.home / catalog if catalog else PACKAGE / "components"
        self.deployments_dir = self.home / get("TESELIA_DEPLOYMENTS_DIR", "deployments")
        # Base de estado (teselia.db) de la CLI y la API, y la clave de cifrado de las claves de los despliegues
        # (vacía = se genera en <state_dir>/secret.key)
        self.state_dir = self.home / get("TESELIA_STATE_DIR", "state")
        self.secret_key = get("TESELIA_SECRET_KEY", "")
        # Límites por contenedor: RAM = estimada × factor (con un mínimo); CPU (núcleos, vacío = sin límite). Cada
        # componente los cambia con sus opciones mem_limit y cpus
        self.mem_limit_factor = float(get("TESELIA_MEM_LIMIT_FACTOR", "2"))
        self.cpus_limit = get("TESELIA_CPUS_LIMIT", "")
        # Monitoreo: aviso si un componente usa más de su estimación × (1 + margen), o su RAM pasa este % del límite
        self.monitor_margin = float(get("TESELIA_MONITOR_MARGIN", "0.2"))
        self.monitor_limit_pct = float(get("TESELIA_MONITOR_LIMIT_PCT", "90"))
        # API y UI (python3 -m teselia serve): interfaz, puerto y token de administrador (vacío = se genera en
        # <state_dir>/api.key)
        self.api_bind = get("TESELIA_API_BIND", "127.0.0.1")
        self.api_port = int(get("TESELIA_API_PORT", "8700"))
        self.api_key = get("TESELIA_API_KEY", "")
        # Interfaz del host donde se publican los puertos (127.0.0.1 = solo esta máquina)
        self.bind = get("TESELIA_BIND", "127.0.0.1")
        # Host que va en la ficha de conexión
        self.public_host = get("TESELIA_PUBLIC_HOST", "localhost")
        # Gateway (Traefik): una sola entrada para los componentes HTTP, por subdominio
        # (<componente>.<despliegue>.<dominio>); off = la ficha da los puertos directos. HTTPS si hay certificado
        # (TESELIA_GATEWAY_CERT y _KEY: archivos PEM, p. ej. uno comodín *.<dominio>)
        self.gateway = get("TESELIA_GATEWAY", "on") != "off"
        self.domain = get("TESELIA_DOMAIN", "localhost")
        self.gateway_bind = get("TESELIA_GATEWAY_BIND", "127.0.0.1")
        self.gateway_port = int(get("TESELIA_GATEWAY_PORT", "8780"))
        self.gateway_cert = get("TESELIA_GATEWAY_CERT", "") and str(self.home / get("TESELIA_GATEWAY_CERT", ""))
        self.gateway_key = get("TESELIA_GATEWAY_KEY", "") and str(self.home / get("TESELIA_GATEWAY_KEY", ""))
        # Let's Encrypt (en un servidor): con un correo, un certificado por subdominio (desafío TLS-ALPN: el gateway
        # debe recibir el puerto 443 desde internet). ACME_CA vacío = el de producción
        self.gateway_acme_email = get("TESELIA_GATEWAY_ACME_EMAIL", "")
        self.gateway_acme_ca = get("TESELIA_GATEWAY_ACME_CA", "") or "https://acme-v02.api.letsencrypt.org/directory"
        # Rutas del gateway (un archivo por despliegue; las lee Traefik). Una para toda la máquina
        self.gateway_dir = self.home / get("TESELIA_GATEWAY_DIR", "gateway")
        # Caché de modelos de Hugging Face, compartida por todos los despliegues (cada modelo se descarga una vez)
        self.hf_cache = self.home / get("TESELIA_HF_CACHE", "cache/huggingface")
        # Registro de las imágenes propias (rag, reader): <registro>/teselia-<componente>:<versión de Teselia>
        self.registry = get("TESELIA_REGISTRY", "ghcr.io/famveer").rstrip("/")
        # Idioma de la CLI (en, es, pt; vacío = el del sistema). La API usa el de cada petición (Accept-Language)
        self.lang = get("TESELIA_LANG", "")
        # Token de Hugging Face: solo para modelos privados o con acceso restringido
        self.hf_token = get("TESELIA_HF_TOKEN", "")

    @property
    def gateway_tls(self) -> bool:
        """El gateway habla HTTPS (certificado propio o Let's Encrypt): también lleva vectors y cache (TCP con TLS)."""
        return self.gateway and bool(self.gateway_cert or self.gateway_acme_email)

    def gateway_url(self, host: str) -> str:
        """URL de un subdominio por el gateway (sin el puerto si es el de siempre del esquema)."""
        scheme = "https" if self.gateway_tls else "http"
        port = "" if self.gateway_port == {"http": 80, "https": 443}[scheme] else f":{self.gateway_port}"
        return f"{scheme}://{host}{port}"

    def gateway_route_tls(self) -> dict:
        """Lo que va en cada ruta del gateway: TLS con Let's Encrypt (resolvedor le), con el certificado propio o nada."""
        return {"tls": {"certResolver": "le"} if self.gateway_acme_email else {}} if self.gateway_tls else {}

    @property
    def api_host(self) -> str:
        """Subdominio de la UI y la API en el gateway (teselia.<dominio>)."""
        return f"teselia.{self.domain}"
