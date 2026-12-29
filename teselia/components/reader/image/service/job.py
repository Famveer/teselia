"""Una lectura, en su propio proceso (PyMuPDF no admite hilos): lee el archivo subido (path) o lo descarga de S3 a un
temporal, y manda por conn cada mensaje: {"progress"}, y al final {"result"} o {"error"}."""
import logging
import os
import tempfile
from dataclasses import asdict
from multiprocessing.connection import Connection
from pathlib import Path

import boto3
from botocore.config import Config

from service.config import settings
from service.readers.base import ReaderConfig
from service.readers.document_reader import DocumentReader

logger = logging.getLogger("reader")

# Largo máximo del mensaje de error
MAX_MESSAGE_CHARS = 1000


def read_job(conn: Connection, bucket: str, key: str, filename: str, path: str = "") -> None:
    # Tesseract usa varios hilos por proceso; con OCR_WORKERS páginas en paralelo, uno por proceso
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    try:
        extension = Path(filename or key).suffix.lower()
        if path:
            result = _read(conn, path, extension)
        else:
            with tempfile.NamedTemporaryFile(suffix=extension) as tmp:
                conn.send({"progress": "Descargando el archivo"})
                s3 = boto3.client("s3", endpoint_url=settings.S3_ENDPOINT, region_name=settings.S3_REGION,
                                  aws_access_key_id=settings.S3_ACCESS_KEY, aws_secret_access_key=settings.S3_SECRET_KEY,
                                  config=Config(s3={"addressing_style": "path"}))
                s3.download_file(bucket, key, tmp.name)
                result = _read(conn, tmp.name, extension)
        conn.send({"result": {"sections": [asdict(s) for s in result.sections], "stats": result.stats}})
    except Exception as e:
        # UnreadableDocument trae su código (illegible); ValueError = mensaje para el admin; lo demás, con su tipo
        message = str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}"
        if not hasattr(e, "code"):
            logger.exception("Error leyendo %s/%s", bucket, key)
        conn.send({"error": {"code": getattr(e, "code", "processing_failed"), "message": message[:MAX_MESSAGE_CHARS]}})
    finally:
        conn.close()


def _read(conn: Connection, path: str, extension: str):
    conn.send({"progress": "Extrayendo el texto"})
    config = ReaderConfig.from_settings(lambda message: conn.send({"progress": message}))
    return DocumentReader(config).read(path, extension)
