"""API del reader: POST /v1/read (un archivo del S3 del despliegue), POST /v1/read/file?filename=… (el archivo en el
cuerpo de la petición, sin S3) y GET /v1/formats (con Authorization: Bearer), /health y /metrics (Prometheus).

Cada lectura corre en un proceso propio (service/job.py; PyMuPDF no admite hilos) y, como mucho, READER_WORKERS a la
vez. La respuesta es NDJSON: los avisos de progreso del lector según llegan, un ping cada READER_PING_SECONDS sin
avisos (también mientras espera turno) y el resultado o el error al final. Si el cliente cierra la conexión, el proceso
de la lectura se termina.

?format=text: solo el texto (text/plain, las secciones separadas por una línea en blanco); ?format=pages: JSON con una
entrada por sección, su origen y su texto ([{"page": 1, "text": "…"}]). Los dos responden al terminar la lectura (un
error: 422 con {"code", "message"}).
ponytail: sin pings en text/pages; un PDF largo con OCR puede pasar el tiempo de espera del cliente (usa el NDJSON).

ponytail: uvicorn de un solo proceso (las lecturas ya van en procesos aparte); así las métricas de Prometheus no
necesitan el modo multiproceso. Si la API misma se vuelve cuello de botella, varios procesos con PROMETHEUS_MULTIPROC_DIR.
"""
import asyncio
import json
import logging
import multiprocessing
import os
import secrets
import tempfile
import time
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, StreamingResponse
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


# stream: NDJSON con el progreso; text: solo el texto; pages: el texto por sección (página, diapositiva, hoja)
Format = Literal["stream", "text", "pages"]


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
        app.add_api_route("/v1/read/file", self.read_file, methods=["POST"], dependencies=[Depends(self.require_token)],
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

    async def read(self, body: ReadRequest, request: Request, format: Format = "stream"):
        extension = self._extension(body.filename or body.key)
        if not settings.S3_ACCESS_KEY:
            raise HTTPException(status_code=400, detail="El despliegue no tiene storage: usa POST /v1/read/file")
        return await self._respond(self._stream(body, extension, request), format)

    async def read_file(self, filename: str, request: Request, format: Format = "stream"):
        """El archivo va en el cuerpo (curl --data-binary @doc.pdf "…/v1/read/file?filename=doc.pdf"): se guarda en un
        temporal, que se borra al terminar la lectura."""
        extension = self._extension(filename)
        limit = settings.READER_MAX_FILE_MB * 1024 * 1024
        fd, path = tempfile.mkstemp(suffix=extension)
        try:
            size = 0
            with os.fdopen(fd, "wb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(status_code=413, detail=f"Archivo de más de {settings.READER_MAX_FILE_MB} MB")
                    f.write(chunk)
        except BaseException:
            os.unlink(path)
            raise
        body = ReadRequest(bucket="", key=filename, filename=filename)
        return await self._respond(self._stream(body, extension, request, path), format)

    @staticmethod
    async def _respond(lines, format: str):
        if format == "stream":
            return StreamingResponse(lines, media_type="application/x-ndjson")
        last = {}
        async for line in lines:
            last = json.loads(line)
        if "result" not in last:
            raise HTTPException(status_code=422, detail=last.get("error") or {"code": "cancelled", "message": ""})
        sections = last["result"]["sections"]
        if format == "pages":
            return [{**s["metadata"], "text": s["text"]} for s in sections]
        return PlainTextResponse("\n\n".join(s["text"] for s in sections))

    @staticmethod
    def _extension(filename: str) -> str:
        extension = Path(filename).suffix.lower()
        if not is_supported(extension):
            raise HTTPException(status_code=415, detail=f"Formato no soportado: {extension or '(sin extensión)'} "
                                                        f"(soportados: {', '.join(extensions())})")
        return extension

    # ===================== Lectura =====================
    async def _stream(self, body: ReadRequest, extension: str, request: Request, path: str = ""):
        """path: el archivo subido (se borra al final); sin él, se descarga del S3."""
        lines = self._read(body, extension, request, path)
        try:
            async for line in lines:
                yield line
        finally:
            # Ya, no cuando lo recoja Python: si el cliente cortó, termina el proceso y libera el turno
            await lines.aclose()
            if path:
                os.unlink(path)

    async def _read(self, body: ReadRequest, extension: str, request: Request, path: str):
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
        process = CONTEXT.Process(target=read_job, args=(child, body.bucket, body.key, body.filename, path),
                                  daemon=True)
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
