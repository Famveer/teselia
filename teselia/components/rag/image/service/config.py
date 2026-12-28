from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración del RAG: variables de entorno (las pone el compose.yaml del componente, con las opciones y las
    claves del despliegue). Las dependencias se alcanzan por la red interna del despliegue."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")

    APP_NAME: str = "Teselia RAG"
    VERSION: str = "0.1.0"
    LOG_LEVEL: str = "info"
    # Token de la API (Authorization: Bearer)
    RAG_API_KEY: str = Field(min_length=32)
    # Idioma de los prompts, las respuestas fijas y la búsqueda por palabras (service/languages/<idioma>.yaml)
    RAG_LANGUAGE: str = "es"

    # Dependencias obligatorias
    VECTORS_URL: str
    CACHE_URL: str
    S3_ENDPOINT: str
    S3_ACCESS_KEY: str
    S3_SECRET_KEY: str
    S3_REGION: str = "us-east-1"
    # Bucket de los archivos subidos (se crea al arrancar)
    S3_BUCKET: str = "rag"
    READER_URL: str
    READER_API_KEY: str
    READER_TIMEOUT_SECONDS: float = 120
    EMBEDDINGS_URL: str
    EMBEDDINGS_API_KEY: str
    EMBEDDINGS_MODEL: str
    EMBEDDINGS_BATCH_SIZE: int = 32
    EMBEDDINGS_TIMEOUT_SECONDS: float = 120
    # Opcionales: sin token, el componente no está en el despliegue (sin reordenar / sin generar respuesta)
    RERANKER_URL: str = "http://reranker:80"
    RERANKER_API_KEY: str = ""
    RERANKER_MODEL: str = ""
    RERANKER_TIMEOUT_SECONDS: float = 30
    LLM_URL: str = "http://llm:8000"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    LLM_TIMEOUT_SECONDS: float = 300

    # Pool de conexiones a la base de vectores por proceso
    DB_POOL_MIN: int = 1
    DB_POOL_MAX: int = 10
    DB_POOL_TIMEOUT_SECONDS: float = 30.0

    # Documentos
    MAX_UPLOAD_MB: int = 100
    INGEST_QUEUE_NAME: str = "teselia:rag:ingest"
    INGEST_WORKERS: int = 2
    INGEST_JOB_TIMEOUT_MINUTES: int = 120
    INGEST_RESULT_TTL_HOURS: int = 24
    INGEST_FAILURE_TTL_DAYS: int = 7
    CHUNK_TYPE: str = "tokens"
    CHUNK_SIZE: int = 450
    CHUNK_OVERLAP: int = 50
    # Caché de Hugging Face montada en el worker (tokenizador del modelo de embeddings)
    TOKENIZER_CACHE_DIR: str = "/hf_cache"
    # Avisos de cada cambio de estado de un documento (vacío = sin avisos), firmados con WEBHOOK_SECRET
    WEBHOOK_URL: str = ""
    WEBHOOK_SECRET: str = ""
    WEBHOOK_RETRIES: int = 3
    WEBHOOK_TIMEOUT_SECONDS: float = 10

    # Búsqueda: candidatos de cada buscador (semantic = vectores, lexical = palabras), fusionados con RRF
    RAG_RETRIEVERS: str = "semantic,lexical"
    RAG_RETRIEVER_WEIGHTS: str = ""
    RAG_RRF_K: int = 60
    RAG_TOP_K_CANDIDATES: int = 100
    RAG_MIN_SIMILARITY: float = 0.80
    # Reranker: reordena los mejores candidatos; su puntuación decide si hay contexto
    RAG_RERANK_TOP_K: int = 20
    RAG_MIN_RERANK_SCORE: float = 0.30
    RAG_MAX_CONTEXTS: int = 8
    RAG_REFERENCE_EXCERPT_CHARS: int = 300
    RAG_MIN_QUESTION_CHARS: int = 10
    RAG_MAX_QUESTION_CHARS: int = 2000
    RAG_HISTORY_MESSAGES: int = 6
    RAG_CONTEXTUALIZE: bool = True
    RAG_TEMPERATURE: float = 0.2
    RAG_TOP_P: float = 0.95
    RAG_MAX_ANSWER_TOKENS: int = 1024
    # Caché de respuestas (solo preguntas sin historial)
    RAG_CACHE_ENABLED: bool = True
    RAG_CACHE_TTL_MINUTES: int = 60

    @property
    def reranker_enabled(self) -> bool:
        return bool(self.RERANKER_API_KEY)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.LLM_API_KEY)

    @property
    def rag_retrievers(self):
        return [s.strip() for s in self.RAG_RETRIEVERS.split(",") if s.strip()]

    @property
    def rag_retriever_weights(self):
        """Peso de cada buscador en la fusión (mismo orden que RAG_RETRIEVERS); vacío = 1 para todos."""
        weights = [float(w) for w in self.RAG_RETRIEVER_WEIGHTS.split(",") if w.strip()]
        return weights or [1.0] * len(self.rag_retrievers)

    @property
    def prefixes(self):
        """(prefijo de preguntas, prefijo de fragmentos) que pide el modelo de embeddings."""
        # ponytail: solo e5 usa prefijos entre los modelos del catálogo; otro modelo con prefijos, agregarlo aquí
        return ("query: ", "passage: ") if "e5" in self.EMBEDDINGS_MODEL.lower() else ("", "")


settings = Settings()
