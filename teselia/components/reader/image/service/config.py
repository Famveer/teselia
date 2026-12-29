from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración del reader: variables de entorno (las pone el compose.yaml del componente)."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")

    APP_NAME: str = "Teselia Reader"
    VERSION: str = "0.1.0"
    READER_DOCS: bool = False
    LOG_LEVEL: str = "info"
    # Token de /v1 (cabecera Authorization: Bearer <token>)
    READER_API_KEY: str = Field(min_length=32)
    # S3 de donde lee /v1/read (el componente storage del despliegue; vacío = sin storage, solo /v1/read/file)
    S3_ENDPOINT: str = ""
    S3_ACCESS_KEY: str = ""
    S3_SECRET_KEY: str = ""
    S3_REGION: str = "us-east-1"
    # Documentos que se leen a la vez (un proceso cada uno); los demás esperan su turno
    READER_WORKERS: int = 2
    # Tamaño máximo de un archivo subido a /v1/read/file (MB)
    READER_MAX_FILE_MB: int = 100
    # Cada cuánto se manda una línea {"ping": true} mientras no hay progreso (segundos)
    READER_PING_SECONDS: float = 15

    # OCR (páginas escaneadas de PDF) y calidad: ver .env.example
    OCR_LANGUAGES: str = "spa+por+eng"
    OCR_DPI: int = 300
    OCR_WORKERS: int = 4
    OCR_MIN_CONFIDENCE: float = 70
    OCR_MIN_LEGIBLE_PERCENT: float = 80
    OCR_MIN_CHARS: int = 50
    OCR_MIN_WORDS: int = 10
    OCR_MAX_SYMBOL_RATIO: float = 0.7


settings = Settings()
