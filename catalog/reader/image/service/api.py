"""API del reader: POST /v1/read y GET /v1/formats (con Authorization: Bearer), /health y /metrics (Prometheus).

Cada lectura corre en un proceso propio (service/job.py; PyMuPDF no admite hilos) y, como mucho, READER_WORKERS a la
vez. La respuesta es NDJSON: los avisos de progreso del lector según llegan, un ping cada READER_PING_SECONDS sin
avisos (también mientras espera turno) y el resultado o el error al final. Si el cliente cierra la conexión, el proceso
de la lectura se termina.

ponytail: uvicorn de un solo proceso (las lecturas ya van en procesos aparte); así las métricas de Prometheus no
necesitan el modo multiproceso. Si la API misma se vuelve cuello de botella, varios procesos con PROMETHEUS_MULTIPROC_DIR.
"""
import asyncio
import json
import logging
import multiprocessing
import secrets
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import Counter, Gauge, Histogram, make_asgi_app
from pydantic import BaseModel

from service.formats import FORMATS, extensions, is_supported
from service.config import settings
from service.job import read_job

logger = logging.getLogger("reader")

READS = Counter("reader_reads_total", "Lecturas terminadas, por formato y resultado (ok, illegible, cancelled...)",
                ["format", "result"])
DURATION = Histogram("reader_read_seconds", "Duración de las lecturas correctas, por formato", ["format"],
                     buckets=(1, 5, 15, 30, 60, 120, 300, 600, 1200, 3600))
PAGES = Counter("reader_pages_total", "Páginas de PDF leídas, por tipo (digital, ocr, illegible)", ["kind"])
ACTIVE = Gauge("reader_reads_active", "Lecturas en curso")
WAITING = Gauge("reader_reads_waiting", "Lecturas esperando turno (READER_WORKERS ocupados)")

# Procesos de las lecturas: forkserver (no fork: este proceso tiene hilos). Precarga los lectores una vez
CONTEXT = multiprocessing.get_context("forkserver")
CONTEXT.set_forkserver_preload(["service.job"])


class ReadRequest(BaseModel):
    bucket: str
    key: str
    filename: str


class ReaderAPI:

    def __init__(self):
        self.slots = asyncio.Semaphore(max(settings.READER_WORKERS, 1))

    def create(self) -> FastAPI:
        logging.basicConfig(level=settings.LOG_LEVEL.upper(),
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        app = FastAPI(title=settings.APP_NAME, version=settings.VERSION, redoc_url=None,
                      docs_url="/docs" if settings.READER_DOCS else None,
                      openapi_url="/openapi.json" if settings.READER_DOCS else None)
        app.add_api_route("/v1/read", self.read, methods=["POST"], dependencies=[Depends(self.require_token)],
                          tags=["Lectura"])
        app.add_api_route("/v1/formats", self.formats, methods=["GET"], dependencies=[Depends(self.require_token)],
                          tags=["Lectura"])
        app.add_api_route("/health", self.health, methods=["GET"], tags=["Estado"])
        app.mount("/metrics", make_asgi_app())
        return app

    @staticmethod
    def require_token(credentials: HTTPAuthorizationCredentials = Depends(HTTPBearer(auto_error=False))) -> None:
        token = credentials.credentials if credentials else ""
        if not secrets.compare_digest(token.encode(), settings.READER_API_KEY.encode()):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token no válido",
                                headers={"WWW-Authenticate": "Bearer"})

    @staticmethod
    def formats():
        """Formatos que sabe leer: extensión → tipo MIME."""
        return FORMATS

    @staticmethod
    def health():
        return {"status": "ok", "version": settings.VERSION}

    async def read(self, body: ReadRequest, request: Request):
        extension = Path(body.filename or body.key).suffix.lower()
        if not is_supported(extension):
            raise HTTPException(status_code=415, detail=f"Formato no soportado: {extension or '(sin extensión)'} "
                                                        f"(soportados: {', '.join(extensions())})")
        return StreamingResponse(self._stream(body, extension, request), media_type="application/x-ndjson")

    # ===================== Lectura =====================
    async def _stream(self, body: ReadRequest, extension: str, request: Request):
        fmt = extension.lstrip(".")
        result = "cancelled"
        WAITING.inc()
        try:
            while True:  # espera turno, con pings para que el cliente no corte por tiempo
                try:
                    await asyncio.wait_for(self.slots.acquire(), settings.READER_PING_SECONDS)
                    break
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        return
                    yield self._line({"progress": "Esperando turno para leer el documento"})
        finally:
            WAITING.dec()
        ACTIVE.inc()
        started = time.monotonic()
        parent, child = CONTEXT.Pipe(duplex=False)
        process = CONTEXT.Process(target=read_job, args=(child, body.bucket, body.key, body.filename), daemon=True)
        try:
            process.start()
            child.close()
            while True:
                ready = await run_in_threadpool(parent.poll, settings.READER_PING_SECONDS)
                if await request.is_disconnected():
                    break
                if not ready:
                    if not process.is_alive():
                        raise EOFError
                    yield self._line({"ping": True})
                    continue
                message = parent.recv()
                yield self._line(message)
                if "result" in message:
                    result = "ok"
                    self._observe(fmt, message["result"]["stats"], time.monotonic() - started)
                    break
                if "error" in message:
                    result = message["error"]["code"]
                    break
        except EOFError:
            result = "processing_failed"
            logger.error("El proceso de lectura de %s terminó sin respuesta (código %s)", body.key, process.exitcode)
            yield self._line({"error": {"code": result, "message": "La lectura se interrumpió (proceso terminado: "
                                                                   f"código {process.exitcode})"}})
        finally:
            if process.is_alive():  # cancelada (el cliente cerró la conexión)
                process.terminate()
            await run_in_threadpool(process.join, 5)
            parent.close()
            self.slots.release()
            ACTIVE.dec()
            READS.labels(fmt, result).inc()
            logger.info("Lectura de %s: %s en %.1f s", body.key, result, time.monotonic() - started)

    @staticmethod
    def _observe(fmt: str, stats: dict, seconds: float) -> None:
        DURATION.labels(fmt).observe(seconds)
        if stats.get("pages"):
            illegible = len(stats.get("illegible_pages") or [])
            PAGES.labels("ocr").inc(stats.get("ocr_pages", 0))
            PAGES.labels("illegible").inc(illegible)
            PAGES.labels("digital").inc(max(stats["pages"] - stats.get("ocr_pages", 0) - illegible, 0))

    @staticmethod
    def _line(message: dict) -> bytes:
        return (json.dumps(message, ensure_ascii=False) + "\n").encode()
