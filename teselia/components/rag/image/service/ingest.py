"""Ingesta de documentos: archivo en S3 → texto (reader) → fragmentos → embeddings → base de vectores.

La API guarda el archivo, crea el documento (pending) y lo encola; el worker (service/worker.py) lo procesa. El
estado queda en la base (GET /v1/collections/<c>/documents/<id>): cada etapa (extraction → chunking → embedding →
indexing), el progreso, el final (ready) o el error. Con WEBHOOK_URL, cada cambio de estado o de etapa se avisa
también por POST, firmado con WEBHOOK_SECRET. Si el documento se borra mientras se procesa, el trabajo se detiene.
"""
import hashlib
import hmac
import json
import logging
import time
from typing import Dict, List

import requests
from rq import Callback, Queue

from service.chunks import Chunker, Section, TokenCounter
from service.clients import EmbeddingsClient, ReaderClient, cache_client
from service.config import settings
from service.store import Deleted, Store

logger = logging.getLogger(__name__)


class IngestError(ValueError):
    """Error con código: illegible (escaneo ilegible) · empty (sin texto) · unsupported · processing_failed."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class IngestQueue:
    """Cola de ingesta (RQ sobre Valkey). La API encola; el worker procesa."""

    # El trabajo se referencia por nombre: la API no carga el tokenizador
    JOB = "service.ingest.IngestJob.run"
    ON_FAILURE = "service.ingest.IngestJob.on_failure"

    def __init__(self):
        # RQ guarda datos binarios y espera trabajos con lecturas largas: sin decode_responses ni socket_timeout
        self.queue = Queue(settings.INGEST_QUEUE_NAME,
                           connection=cache_client(decode_responses=False, socket_timeout=None))

    def enqueue(self, document_id: str) -> None:
        self.queue.enqueue(self.JOB, document_id, job_timeout=settings.INGEST_JOB_TIMEOUT_MINUTES * 60,
                           result_ttl=settings.INGEST_RESULT_TTL_HOURS * 3600,
                           failure_ttl=settings.INGEST_FAILURE_TTL_DAYS * 24 * 3600,
                           on_failure=Callback(self.ON_FAILURE), description=f"Ingesta del documento {document_id}")

    def close(self) -> None:
        self.queue.connection.close()


class Webhook:
    """POST a WEBHOOK_URL con el documento ({"event": "document.updated", "document": {...}}) y la firma
    X-Teselia-Signature: sha256=<HMAC-SHA256 del cuerpo con WEBHOOK_SECRET>. Si no responde, se reintenta; un aviso
    perdido no detiene la ingesta (el estado sigue en GET .../documents/<id>)."""

    @staticmethod
    def send(document: Dict) -> None:
        if not settings.WEBHOOK_URL:
            return
        body = json.dumps({"event": "document.updated", "document": document}, ensure_ascii=False,
                          default=str).encode()
        signature = hmac.new(settings.WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
        headers = {"Content-Type": "application/json", "X-Teselia-Signature": f"sha256={signature}"}
        for attempt in range(1, settings.WEBHOOK_RETRIES + 1):
            try:
                if requests.post(settings.WEBHOOK_URL, data=body, headers=headers,
                                 timeout=settings.WEBHOOK_TIMEOUT_SECONDS).ok:
                    return
            except requests.RequestException as e:
                logger.warning("Webhook sin respuesta (intento %d): %s", attempt, e)
            if attempt < settings.WEBHOOK_RETRIES:
                time.sleep(min(2 ** attempt, 10))
        logger.error("Webhook: no se pudo avisar el estado del documento %s", document.get("id"))


class IngestJob:

    MAX_MESSAGE_CHARS = 1000

    def __init__(self, document_id: str):
        self.id = document_id
        self.store = Store.connect()
        self.document = self.store.get_document(None, document_id, storage=True)
        self.started = time.monotonic()
        self.stage = None

    # ===================== Entradas de RQ =====================
    @classmethod
    def run(cls, document_id: str) -> Dict:
        job = cls(document_id)
        try:
            if not job.document:
                return {"cancelled": True}
            return job.execute()
        finally:
            job.store.close()

    @staticmethod
    def on_failure(job, connection, exc_type, exc_value, traceback) -> None:
        """El proceso del trabajo terminó sin llegar al except (memoria agotada, tiempo agotado, reinicio...)."""
        store = Store.connect()
        try:
            IngestJob.finish(store, job.args[0], status="error", error_code="processing_failed",
                             message=f"El procesamiento se interrumpió: {exc_value}"[:IngestJob.MAX_MESSAGE_CHARS])
            store.delete_chunks(job.args[0])
        except Deleted:
            pass
        finally:
            store.close()

    @staticmethod
    def finish(store: Store, document_id: str, **fields) -> None:
        store.update_document(document_id, **fields)
        Webhook.send(store.get_document(None, document_id))

    # ===================== Pasos =====================
    def execute(self) -> Dict:
        try:
            self.enter("extraction", "Descargando el archivo")
            data = ReaderClient().read(settings.S3_BUCKET, self.document["storage_key"], self.document["filename"],
                                       self.progress)
            sections = [Section(s["text"], s.get("metadata") or {}) for s in data["sections"]]
            self.enter("chunking", "Fragmentando")
            chunker = Chunker.create(settings.CHUNK_TYPE, self.token_counter(), settings.CHUNK_SIZE,
                                     settings.CHUNK_OVERLAP)
            chunks = chunker.split(sections)
            if not chunks:
                raise IngestError("empty", "No se encontró texto en el documento (¿está vacío o es solo imagen?)")
            vectors = self._embed([c.content for c in chunks])
            self.enter("indexing", "Guardando los fragmentos")
            self.store.replace_chunks(self.id, [{"content": c.content, "embedding": v, "token_count": c.token_count,
                                                 "metadata": c.metadata} for c, v in zip(chunks, vectors)])
            seconds = round(time.monotonic() - self.started, 1)
            summary = self._summary(data["stats"], len(chunks), seconds)
            self.finish(self.store, self.id, status="ready", stage=None, message=summary, error_code=None,
                        chunk_count=len(chunks), embedding_model=settings.EMBEDDINGS_MODEL,
                        details={"read": data["stats"], "chunking": chunker.params(), "seconds": seconds})
            logger.info("Documento %s listo: %s", self.id, summary)
            return {"chunks": len(chunks), "seconds": seconds}
        except Deleted:
            logger.info("Documento %s borrado mientras se procesaba: detenido", self.id)
            return {"cancelled": True}
        except Exception as e:  # el documento siempre termina con un estado
            message = (str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}")[:self.MAX_MESSAGE_CHARS]
            logger.exception("Error procesando el documento %s", self.id)
            try:
                self.store.delete_chunks(self.id)
                self.finish(self.store, self.id, status="error", error_code=getattr(e, "code", "processing_failed"),
                            message=message)
            except Deleted:
                return {"cancelled": True}
            return {"error": message}

    def enter(self, stage: str, message: str) -> None:
        """Pasa a la etapa siguiente (se avisa por el webhook)."""
        self.stage = stage
        self.finish(self.store, self.id, status="processing", stage=stage, message=message)

    def progress(self, message: str) -> None:
        """Progreso dentro de la etapa (solo en la base). Si el documento se borró, Deleted corta la lectura."""
        self.store.update_document(self.id, message=message)

    def _embed(self, texts: List[str]) -> List[List[float]]:
        client, batch, vectors = EmbeddingsClient(), max(settings.EMBEDDINGS_BATCH_SIZE, 1), []
        self.enter("embedding", "Generando embeddings")
        for start in range(0, len(texts), batch):
            vectors += client.embed_passages(texts[start:start + batch])
            self.progress(f"Generando embeddings: {len(vectors)}/{len(texts)} fragmentos")
        return vectors

    @staticmethod
    def token_counter() -> TokenCounter:
        return TokenCounter.shared(settings.EMBEDDINGS_MODEL, settings.TOKENIZER_CACHE_DIR)

    @staticmethod
    def _summary(stats: Dict, chunk_count: int, seconds: float) -> str:
        summary = f"{chunk_count} fragmentos en {seconds} s"
        if stats.get("pages"):
            summary += f" · {stats['pages']} páginas"
            if stats.get("ocr_pages"):
                summary += f" ({stats['ocr_pages']} con OCR, confianza {stats['ocr_confidence']:.0f}%)"
        if stats.get("illegible_pages"):
            summary += f" · páginas ilegibles omitidas: {', '.join(map(str, stats['illegible_pages']))}"
        return summary
