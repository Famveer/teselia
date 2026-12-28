"""Clientes de los componentes que usa el RAG, por la red interna del despliegue y con su token (Bearer)."""
import json
import re
import unicodedata
from functools import lru_cache
from typing import BinaryIO, Callable, Dict, Iterator, List, Optional

import boto3
import redis
import requests
from botocore.config import Config
from botocore.exceptions import ClientError

from service.config import settings


class HttpClient:
    """Sesión HTTP con el token del componente."""

    def __init__(self, base_url: str, token: str, timeout: float):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {token}"

    def get(self, path: str, timeout: Optional[float] = None):
        response = self.session.get(f"{self.base_url}{path}", timeout=timeout or self.timeout)
        response.raise_for_status()
        return response.json()

    def post(self, path: str, payload: dict, timeout: Optional[float] = None):
        response = self.session.post(f"{self.base_url}{path}", json=payload, timeout=timeout or self.timeout)
        response.raise_for_status()
        return response.json()


class EmbeddingsClient(HttpClient):
    """Componente embeddings (TEI): vectores normalizados de preguntas y fragmentos, con el prefijo del modelo."""

    def __init__(self):
        super().__init__(settings.EMBEDDINGS_URL, settings.EMBEDDINGS_API_KEY, settings.EMBEDDINGS_TIMEOUT_SECONDS)
        self.query_prefix, self.passage_prefix = settings.prefixes

    def info(self) -> dict:
        """Modelo y máximo de tokens por entrada (max_input_length)."""
        return self.get("/info", timeout=10)

    def embed(self, texts: List[str]) -> List[List[float]]:
        return self.post("/embed", {"inputs": texts, "truncate": True})

    def embed_query(self, question: str) -> List[float]:
        return self.embed([self.query_prefix + question])[0]

    def embed_passages(self, passages: List[str]) -> List[List[float]]:
        return self.embed([self.passage_prefix + p for p in passages])


class RerankerClient(HttpClient):
    """Componente reranker (TEI): relevancia de cada texto para la pregunta (0 a 1), en el orden de texts."""

    def __init__(self):
        super().__init__(settings.RERANKER_URL, settings.RERANKER_API_KEY, settings.RERANKER_TIMEOUT_SECONDS)

    @classmethod
    def create(cls) -> Optional["RerankerClient"]:
        return cls() if settings.reranker_enabled else None

    def rerank(self, query: str, texts: List[str]) -> List[float]:
        if not texts:
            return []
        scores = [0.0] * len(texts)
        for item in self.post("/rerank", {"query": query, "texts": texts, "truncate": True, "raw_scores": False}):
            scores[item["index"]] = float(item["score"])
        return scores


class LLMClient(HttpClient):
    """Componente llm (API de OpenAI; llama.cpp o vllm): chat, chat en streaming y conteo de tokens."""

    def __init__(self):
        super().__init__(settings.LLM_URL, settings.LLM_API_KEY, settings.LLM_TIMEOUT_SECONDS)
        self._llama: Optional[bool] = None

    @classmethod
    def create(cls) -> Optional["LLMClient"]:
        return cls() if settings.llm_enabled else None

    @staticmethod
    def model() -> str:
        """Nombre servido (alias en llama.cpp, --served-model-name en vllm): el modelo elegido en el despliegue."""
        return settings.LLM_MODEL

    def generate_chat_completion(self, messages: List[Dict], model: str, max_tokens: int = 512,
                                 top_p: float = 0.95, temperature: float = 0.7) -> dict:
        return self.post("/v1/chat/completions", {"model": model, "messages": messages, "max_tokens": max_tokens,
                                                  "temperature": temperature, "top_p": top_p})

    def generate_chat_completion_stream(self, messages: List[Dict], model: str, max_tokens: int = 512,
                                        top_p: float = 0.95, temperature: float = 0.7) -> Iterator[Dict]:
        """{"text": fragmento} por cada trozo y, al final, {"finish_reason", "usage"}. El razonamiento que el motor
        separa (reasoning_content) no se incluye."""
        payload = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
                   "top_p": top_p, "stream": True, "stream_options": {"include_usage": True}}
        finish_reason, usage = None, None
        with self.session.post(f"{self.base_url}/v1/chat/completions", json=payload, stream=True,
                               timeout=self.timeout) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line or not line.startswith(b"data: "):
                    continue
                data = line[6:].decode("utf-8")
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                usage = chunk.get("usage") or usage
                for choice in chunk.get("choices", []):
                    text = (choice.get("delta") or {}).get("content")
                    if text:
                        yield {"text": text}
                    finish_reason = choice.get("finish_reason") or finish_reason
        yield {"finish_reason": finish_reason, "usage": usage}

    def is_llama(self) -> bool:
        """El motor es llama.cpp (tiene /props; vllm no). Se pregunta una vez; tras un error, otra vez."""
        if self._llama is None:
            self._llama = self.session.get(f"{self.base_url}/props", timeout=10).status_code == 200
        return self._llama

    def count_tokens(self, messages: List[Dict], model: str) -> Dict:
        """Tokens de los mensajes con la plantilla de chat del modelo y contexto máximo por petición:
        {"count", "max_model_len"}."""
        try:
            if self.is_llama():
                prompt = self.post("/apply-template", {"messages": messages}, timeout=10)["prompt"]
                tokens = self.post("/tokenize", {"content": prompt}, timeout=10)["tokens"]
                n_ctx = self.get("/props", timeout=10)["default_generation_settings"]["n_ctx"]
                return {"count": len(tokens), "max_model_len": n_ctx}
            data = self.post("/tokenize", {"model": model, "messages": messages}, timeout=10)
            return {"count": data["count"], "max_model_len": data["max_model_len"]}
        except (requests.RequestException, KeyError):
            self._llama = None
            raise


class ReaderError(ValueError):
    """La lectura falló. code: illegible (escaneo ilegible) · unsupported · processing_failed."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ReaderClient(HttpClient):
    """Componente reader: POST /v1/read devuelve NDJSON ({"progress"} · {"ping"} · {"result"} o {"error"})."""

    CONNECT_TIMEOUT_SECONDS = 10

    def __init__(self):
        super().__init__(settings.READER_URL, settings.READER_API_KEY, settings.READER_TIMEOUT_SECONDS)

    def formats(self) -> List[str]:
        """Extensiones que sabe leer (.pdf, .docx...)."""
        return list(self.get("/v1/formats", timeout=self.CONNECT_TIMEOUT_SECONDS))

    def read(self, bucket: str, key: str, filename: str, progress: Callable[[str], None]) -> Dict:
        """{"sections": [{"text", "metadata"}], "stats": {...}}. Si progress lanza una excepción, la conexión se
        cierra y el reader detiene la lectura."""
        with self.session.post(f"{self.base_url}/v1/read", json={"bucket": bucket, "key": key, "filename": filename},
                               stream=True, timeout=(self.CONNECT_TIMEOUT_SECONDS, self.timeout)) as response:
            if response.status_code == 415:
                raise ReaderError("unsupported", response.json().get("detail", "Formato no soportado"))
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                message = json.loads(line)
                if "progress" in message:
                    progress(message["progress"])
                elif "result" in message:
                    return message["result"]
                elif "error" in message:
                    raise ReaderError(message["error"]["code"], message["error"]["message"])
        raise ReaderError("processing_failed", "El reader cerró la conexión sin terminar la lectura")


@lru_cache
def reader_formats() -> List[str]:
    """Formatos del reader (se consultan una vez por proceso)."""
    return ReaderClient().formats()


class StorageClient:
    """Componente storage (S3): archivos originales de los documentos en S3_BUCKET."""

    def __init__(self):
        self.bucket = settings.S3_BUCKET
        self.s3 = boto3.client("s3", endpoint_url=settings.S3_ENDPOINT, region_name=settings.S3_REGION,
                               aws_access_key_id=settings.S3_ACCESS_KEY, aws_secret_access_key=settings.S3_SECRET_KEY,
                               config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3}))

    def ensure_bucket(self) -> None:
        """Lo crea si falta. Los procesos de la API arrancan a la vez: que ya exista (lo creó otro) no es error."""
        try:
            self.s3.create_bucket(Bucket=self.bucket)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                raise

    @staticmethod
    def key(collection: str, document_id: str, filename: str) -> str:
        """<colección>/<documento>/<nombre en ASCII> (Créditos 2024.pdf → Creditos_2024.pdf)."""
        ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode()
        name = re.sub(r"[^A-Za-z0-9.\-]+", "_", ascii_name.strip()).strip("._") or "archivo"
        return f"{collection}/{document_id}/{name}"

    def upload(self, key: str, data: BinaryIO, content_type: str) -> None:
        self.s3.upload_fileobj(data, self.bucket, key, ExtraArgs={"ContentType": content_type})

    def delete(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=key)


def cache_client(**options) -> redis.Redis:
    """Valkey (componente cache): caché de respuestas y cola de ingesta. Tiempos cortos: si no responde, quien lo
    usa decide cómo seguir."""
    return redis.Redis.from_url(settings.CACHE_URL, **{"decode_responses": True, "socket_timeout": 5,
                                                       "socket_connect_timeout": 2, **options})
